package com.pddcopilot.core.service;

import com.pddcopilot.core.support.WorkflowValues;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.http.HttpStatus;

@Service
public class DataLifecycleService {
  private static final int BATCH_SIZE = 1000;
  private static final int MAX_ROWS_PER_CATEGORY = 10000;
  private final JdbcTemplate jdbc;
  private final TransactionTemplate transactions;

  private record Category(String key, String title, String description) {}

  private static final List<Category> CATEGORIES = List.of(
      new Category("authentication_events", "登录安全记录", "只保留登录审计所需的哈希标识和时间。"),
      new Category("product_sync_history", "商品同步历史", "清理已结束同步任务及其商品条目；当前商品资料不受影响。"),
      new Category("published_job_outbox", "已发布任务投递记录", "清理已发布的队列投递明细；任务幂等记录仍保留。"),
      new Category("delivered_event_payloads", "已处理平台事件原文", "压缩已处理事件的原始载荷，保留事件去重键和投递状态。"),
      new Category("customer_content", "过期会话内容", "对超过保留期且无未答咨询、运行中 Agent 或未确认发送的会话清除对话正文和买家标识；保留状态与幂等审计记录。此操作不可恢复，默认关闭。"));

  public DataLifecycleService(JdbcTemplate jdbc, PlatformTransactionManager transactionManager) {
    this.jdbc = jdbc;
    this.transactions = new TransactionTemplate(transactionManager);
  }

  public Map<String, Object> overview() {
    var policies = jdbc.queryForList("SELECT category,enabled,retention_days,last_run_at,updated_at FROM data_lifecycle_policies ORDER BY category");
    var policyByCategory = new LinkedHashMap<String, Map<String, Object>>();
    policies.forEach(row -> policyByCategory.put(row.get("category").toString(), row));
    var categories = new ArrayList<Map<String, Object>>();
    for (var category : CATEGORIES) {
      var value = new LinkedHashMap<String, Object>();
      value.put("key", category.key());
      value.put("title", category.title());
      value.put("description", category.description());
      value.put("policy", policyByCategory.get(category.key()));
      value.put("eligible_rows", countEligible(category.key(), cutoff(policyByCategory.get(category.key()))));
      categories.add(value);
    }
    var sizes = jdbc.queryForList("""
        SELECT relname AS table_name,
               pg_total_relation_size(quote_ident(schemaname)||'.'||quote_ident(relname)) AS bytes
        FROM pg_stat_user_tables
        ORDER BY pg_total_relation_size(quote_ident(schemaname)||'.'||quote_ident(relname)) DESC
        LIMIT 12
        """);
    var totalBytes = jdbc.queryForObject("SELECT pg_database_size(current_database())", Long.class);
    var runs = jdbc.queryForList("SELECT id,started_at,finished_at,trigger,category,cutoff_at,affected_rows,outcome,details FROM data_lifecycle_runs ORDER BY started_at DESC LIMIT 30");
    return Map.of("categories", categories, "database_bytes", totalBytes == null ? 0L : totalBytes,
        "largest_tables", sizes, "recent_runs", runs);
  }

  @Transactional
  public Map<String, Object> updatePolicy(String key, boolean enabled, int days) {
    requireCategory(key);
    if (days < 1 || days > 3650) throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "RETENTION_DAYS_OUT_OF_RANGE");
    jdbc.update("UPDATE data_lifecycle_policies SET enabled=?,retention_days=?,updated_at=? WHERE category=?",
        enabled, days, WorkflowValues.nowMillis(), key);
    long now = WorkflowValues.nowMillis();
    jdbc.update("INSERT INTO data_lifecycle_runs(id,started_at,finished_at,trigger,category,cutoff_at,affected_rows,outcome,details) VALUES(?,?,?,?,?,?,?,?,?)",
        WorkflowValues.newId(), now, now, "policy", key, cutoff(policy(key)), 0,
        "policy_updated", "保留期 " + days + " 天；自动清理 " + (enabled ? "已启用" : "已暂停"));
    pruneRunHistory(now);
    return overview();
  }

  public Map<String, Object> preview(String key) {
    var category = requireCategory(key);
    var policy = policy(key);
    var enabled = Boolean.TRUE.equals(policy.get("enabled"));
    var limit = cutoff(policy);
    return Map.of("category", key, "title", category.title(), "enabled", enabled,
        "retention_days", ((Number) policy.get("retention_days")).intValue(),
        "cutoff_at", limit, "eligible_rows", enabled ? countEligible(key, limit) : 0,
        "description", category.description());
  }

  public synchronized Map<String, Object> run(String key, String trigger) {
    return transactions.execute(status -> execute(key, trigger));
  }

  private Map<String, Object> execute(String key, String trigger) {
    var category = requireCategory(key);
    var policy = policy(key);
    var started = WorkflowValues.nowMillis();
    var cutoff = cutoff(policy);
    int affected = Boolean.TRUE.equals(policy.get("enabled")) ? apply(key, cutoff) : 0;
    var finished = WorkflowValues.nowMillis();
    jdbc.update("INSERT INTO data_lifecycle_runs(id,started_at,finished_at,trigger,category,cutoff_at,affected_rows,outcome,details) VALUES(?,?,?,?,?,?,?,?,?)",
        WorkflowValues.newId(), started, finished, trigger, key, cutoff, affected,
        Boolean.TRUE.equals(policy.get("enabled")) ? "completed" : "skipped",
        category.title() + "：" + affected + " 条");
    pruneRunHistory(finished);
    if (Boolean.TRUE.equals(policy.get("enabled")))
      jdbc.update("UPDATE data_lifecycle_policies SET last_run_at=?,updated_at=? WHERE category=?", finished, finished, key);
    return preview(key);
  }

  @Scheduled(cron = "0 20 3 * * *", zone = "Asia/Shanghai")
  public void scheduledCleanup() {
    long now = WorkflowValues.nowMillis();
    for (var category : CATEGORIES) {
      var policy = policy(category.key());
      if (!Boolean.TRUE.equals(policy.get("enabled"))) continue;
      Object lastRun = policy.get("last_run_at");
      if (lastRun instanceof Number number && now - number.longValue() < 23L * 60 * 60 * 1000) continue;
      transactions.execute(status -> execute(category.key(), "scheduled"));
    }
  }

  private int apply(String key, long cutoff) {
    int affected = 0;
    int batch;
    do {
      batch = switch (key) {
        case "authentication_events" -> jdbc.update("DELETE FROM authentication_events WHERE id IN (SELECT id FROM authentication_events WHERE created_at < ? ORDER BY created_at LIMIT ?)", cutoff, BATCH_SIZE);
        case "product_sync_history" -> {
          int items = jdbc.update("DELETE FROM product_sync_items WHERE id IN (SELECT i.id FROM product_sync_items i JOIN product_sync_runs r ON r.id=i.run_id WHERE r.updated_at < ? AND r.state NOT IN ('running','pending') ORDER BY r.updated_at LIMIT ?)", cutoff, BATCH_SIZE);
          int runs = jdbc.update("DELETE FROM product_sync_runs WHERE id IN (SELECT r.id FROM product_sync_runs r WHERE r.updated_at < ? AND r.state NOT IN ('running','pending') AND NOT EXISTS (SELECT 1 FROM product_sync_items i WHERE i.run_id=r.id) ORDER BY r.updated_at LIMIT ?)", cutoff, BATCH_SIZE);
          yield items + runs;
        }
        case "published_job_outbox" -> jdbc.update("DELETE FROM job_outbox WHERE id IN (SELECT id FROM job_outbox WHERE state='published' AND published_at < ? ORDER BY published_at LIMIT ?)", cutoff, BATCH_SIZE);
        case "delivered_event_payloads" -> jdbc.update("UPDATE pdd_event_spool SET payload='{}' WHERE id IN (SELECT id FROM pdd_event_spool WHERE state='delivered' AND delivered_at < ? AND payload <> '{}' ORDER BY delivered_at LIMIT ?)", cutoff, BATCH_SIZE);
        case "customer_content" -> redactOldConversations(cutoff);
        default -> throw new IllegalArgumentException("未知的数据类别");
      };
      affected += batch;
    } while (batch >= BATCH_SIZE && affected < MAX_ROWS_PER_CATEGORY);
    return affected;
  }

  private long countEligible(String key, long cutoff) {
    String sql = switch (key) {
      case "authentication_events" -> "SELECT count(*) FROM authentication_events WHERE created_at < ?";
      case "product_sync_history" -> "SELECT (SELECT count(*) FROM product_sync_items i JOIN product_sync_runs r ON r.id=i.run_id WHERE r.updated_at < ? AND r.state NOT IN ('running','pending')) + (SELECT count(*) FROM product_sync_runs r WHERE r.updated_at < ? AND r.state NOT IN ('running','pending'))";
      case "published_job_outbox" -> "SELECT count(*) FROM job_outbox WHERE state='published' AND published_at < ?";
      case "delivered_event_payloads" -> "SELECT count(*) FROM pdd_event_spool WHERE state='delivered' AND delivered_at < ? AND payload <> '{}'";
      case "customer_content" -> "SELECT count(*) FROM conversations c WHERE c.updated_at < ? AND (c.buyer_ref NOT LIKE 'expired:%' OR EXISTS (SELECT 1 FROM messages m WHERE m.conversation_id=c.id AND m.content <> '[历史内容已按保留策略清除]')) AND NOT EXISTS (SELECT 1 FROM reply_questions q WHERE q.conversation_id=c.id AND q.answered_at IS NULL) AND NOT EXISTS (SELECT 1 FROM send_commands sc JOIN send_command_context sx ON sx.id=sc.id WHERE sx.conversation_id=c.id AND sc.state NOT IN ('sent','send_failed')) AND NOT EXISTS (SELECT 1 FROM messages m JOIN agent_runs r ON r.message_id=m.id WHERE m.conversation_id=c.id AND r.state IN ('queued','running'))";
      default -> throw new IllegalArgumentException("未知的数据类别");
    };
    Long count = key.equals("product_sync_history") ? jdbc.queryForObject(sql, Long.class, cutoff, cutoff)
        : jdbc.queryForObject(sql, Long.class, cutoff);
    return count == null ? 0L : count;
  }

  private int redactOldConversations(long cutoff) {
    var ids = jdbc.queryForList("SELECT c.id FROM conversations c WHERE c.updated_at < ? AND (c.buyer_ref NOT LIKE 'expired:%' OR EXISTS (SELECT 1 FROM messages m WHERE m.conversation_id=c.id AND m.content <> '[历史内容已按保留策略清除]')) AND NOT EXISTS (SELECT 1 FROM reply_questions q WHERE q.conversation_id=c.id AND q.answered_at IS NULL) AND NOT EXISTS (SELECT 1 FROM send_commands sc JOIN send_command_context sx ON sx.id=sc.id WHERE sx.conversation_id=c.id AND sc.state NOT IN ('sent','send_failed')) AND NOT EXISTS (SELECT 1 FROM messages m JOIN agent_runs r ON r.message_id=m.id WHERE m.conversation_id=c.id AND r.state IN ('queued','running')) ORDER BY c.updated_at LIMIT ? FOR UPDATE OF c SKIP LOCKED", String.class, cutoff, BATCH_SIZE);
    if (ids.isEmpty()) return 0;
    String placeholders = String.join(",", java.util.Collections.nCopies(ids.size(), "?"));
    Object[] params = ids.toArray();
    String in = " (" + placeholders + ")";
    jdbc.update("DELETE FROM platform_read_markers pr USING conversations c WHERE pr.shop_id=c.shop_id AND pr.buyer_ref=c.buyer_ref AND c.id IN" + in, params);
    jdbc.update("UPDATE messages SET content='[历史内容已按保留策略清除]',media_json=NULL WHERE conversation_id IN" + in, params);
    jdbc.update("UPDATE drafts SET content='[历史内容已按保留策略清除]',citations='[]',product_cards='[]' WHERE message_id IN (SELECT id FROM messages WHERE conversation_id IN" + in + ")", params);
    jdbc.update("UPDATE decisions SET final_content='[历史内容已按保留策略清除]',product_cards='[]' WHERE draft_id IN (SELECT d.id FROM drafts d JOIN messages m ON m.id=d.message_id WHERE m.conversation_id IN" + in + ")", params);
    jdbc.update("UPDATE manual_replies SET content='[历史内容已按保留策略清除]' WHERE conversation_id IN" + in, params);
    jdbc.update("UPDATE agent_runs SET result=NULL WHERE message_id IN (SELECT id FROM messages WHERE conversation_id IN" + in + ")", params);
    jdbc.update("UPDATE agent_execution_results SET request_payload='{}',result=NULL WHERE run_id IN (SELECT r.id FROM agent_runs r JOIN messages m ON m.id=r.message_id WHERE m.conversation_id IN" + in + ")", params);
    jdbc.update("UPDATE conversations SET buyer_ref='expired:' || id WHERE id IN" + in, params);
    return ids.size();
  }

  private Map<String, Object> policy(String key) {
    return jdbc.queryForMap("SELECT category,enabled,retention_days,last_run_at,updated_at FROM data_lifecycle_policies WHERE category=?", key);
  }

  private long cutoff(Map<String, Object> policy) {
    int days = ((Number) policy.get("retention_days")).intValue();
    return WorkflowValues.nowMillis() - days * 24L * 60 * 60 * 1000;
  }

  private Category requireCategory(String key) {
    return CATEGORIES.stream().filter(item -> item.key().equals(key)).findFirst()
        .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "DATA_CATEGORY_NOT_FOUND"));
  }

  private void pruneRunHistory(long now) {
    jdbc.update("DELETE FROM data_lifecycle_runs WHERE started_at < ?", now - 365L * 24 * 60 * 60 * 1000);
  }
}
