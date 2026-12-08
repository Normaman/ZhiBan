"""Build the frozen, synthetic retrieval/chunking dataset from curated cases."""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "evals/retrieval_chunking_cases.jsonl"


SHOP_HANDBOOK = {
    "document_id": "doc-shared-service-handbook",
    "title": "店铺客服接待与资料核对手册",
    "blocks": [
        {"id": "handbook-service", "text": "接待说明：客服应先确认买家正在咨询的商品、规格或订单，再查看对应资料。商品名称相似、图片相近，不代表规格、价格、库存或售后条件相同。买家只说‘这个’时，应结合当前会话选中的商品和前文指代，不要自行切换到别的商品。", "role": "context"},
        {"id": "handbook-price-stock", "text": "价格与库存：商品价格、活动和可售库存可能随平台变化。回答实时价格或库存前应读取当前平台商品数据，并说明对应规格；静态知识资料只能解释规格含义和规则，不能替代实时数据。不同规格的价格和库存需要逐项对应，不能把一个规格的数据套到整件商品。", "role": "hard_negative"},
        {"id": "handbook-shipping", "text": "发货与物流：商家承诺的发货时间和快递运输时间是不同概念。是否预售、发货截止日期、地区限制及运费规则应以当前商品页面或已确认的店铺政策为准；资料没有写明的地区或条件不能类推。物流轨迹和订单状态应以平台订单页面的最新记录为准。", "role": "hard_negative"},
        {"id": "handbook-after-sales", "text": "售后接待：退货、换货、退款和维修可能有不同条件。需要核对适用商品、申请时间、商品状态、凭证要求和费用承担方；已提交申请不等于平台已经审核或退款到账。通用接待说明不构成对单笔订单结果或处理时限的承诺。", "role": "hard_negative"},
    ],
}


def block(block_id, text, role):
    return {"id": block_id, "text": text, "role": role}


def family(name, query, paraphrase, blocks, required, forbidden, tags, abstention=None):
    return {
        "family_id": name,
        "query": query,
        "paraphrase": paraphrase,
        "blocks": blocks,
        "required_evidence": required,
        "forbidden_evidence": forbidden,
        "abstention_evidence": abstention or [],
        "tags": tags,
    }


FAMILIES = [
    family("unit-count-vs-stock", "一套实际包含几张？", "这份商品里一共装了多少张？", [
        block("unit-main", "波兰纪念币甲：每套包含3枚，包装内不附收纳册。", "relevant"),
        block("unit-near", "波兰纪念币甲当前可售库存为18套；库存数量不代表每套包含数量。", "hard_negative"),
        block("unit-other", "波兰纪念币乙每套包含5枚，与甲款规格不同。", "hard_negative"),
        block("unit-context", "买家问每套数量时，应说明商品甲每套3枚，不要把库存套数当作枚数。", "context"),
    ], ["unit-main"], ["unit-near", "unit-other"], ["semantic_paraphrase", "hard_negative"]),
    family("unit-count-exception", "套装里含不含保护册？", "购买这套会一起收到保护册吗？", [
        block("book-main", "收藏套装丙包含4张纸币和1个透明保护册。", "relevant"),
        block("book-exception", "保护册仅随收藏套装丙发放，单张装和双张装均不含保护册。", "condition"),
        block("book-near", "单张装包含1张纸币，不含保护册。", "hard_negative"),
        block("book-noise", "商品图片中的展示盒仅用于拍摄，不随商品发货。", "hard_negative"),
    ], ["book-main", "book-exception"], ["book-near", "book-noise"], ["boundary_condition", "multi_evidence", "hard_negative"]),
    family("lowest-price-scope", "店里最低价的纸币是哪款？", "目前全店纸币商品里价格最低的是哪个？", [
        block("price-a", "法国纸币甲：单张装拼单价8元，套装拼单价19元。", "relevant"),
        block("price-b", "法国纸币乙：单张装拼单价6元，礼盒装拼单价25元。", "relevant"),
        block("price-c", "比利时纸币丙：单张装拼单价9元。", "relevant"),
        block("price-def", "比较全店最低价时按当前上架规格的拼单价比较；不把单买价、券后价或已下架规格混入。", "condition"),
        block("price-near", "法国纸币乙单买价为12元。", "hard_negative"),
    ], ["price-a", "price-b", "price-c", "price-def"], ["price-near"], ["multi_evidence", "hard_negative", "ranking"]),
    family("lowest-price-ambiguous", "最低价按拼单价还是单买价？", "你们说的最低价是拼单价格口径吗？", [
        block("price-rule", "商品价格比较默认使用商品当前有效规格的拼单价；买家明确询问单买时才比较单买价。", "relevant"),
        block("price-group", "法国纸币甲拼单价8元，单买价10元。", "context"),
        block("price-other", "法国纸币乙拼单价6元，单买价12元。", "hard_negative"),
        block("price-coupon", "优惠券后的实际支付金额因账号和活动变化，不作为固定商品售价。", "condition"),
    ], ["price-rule"], ["price-coupon"], ["scope", "policy_boundary"]),
    family("stock-vs-presale", "预售商品也按48小时发货吗？", "预售款付款后两天内会发出吗？", [
        block("stock-policy", "现货商品付款后48小时内发出。", "hard_negative"),
        block("presale-policy", "预售商品不适用现货48小时规则，须按商品页面标注的最晚发货日期发货。", "relevant"),
        block("presale-date", "预售款波兰纸币丁页面标注最晚发货日为12月20日。", "relevant"),
        block("weekend", "物流揽收后运输时效由承运商决定，不等于商家发货时限。", "hard_negative"),
    ], ["presale-policy", "presale-date"], ["stock-policy", "weekend"], ["boundary_condition", "multi_evidence", "hard_negative"]),
    family("presale-date-scope", "波兰纸币丁最晚哪天发货？", "丁款预售页面承诺的发货截止日期是什么？", [
        block("date-ding", "波兰纸币丁为预售商品，最晚发货日期是12月20日。", "relevant"),
        block("date-wu", "波兰纸币戊为现货，付款后48小时内发出。", "hard_negative"),
        block("date-old", "波兰纸币丁旧页面曾标注12月10日，已被12月20日的新规则替代。", "hard_negative"),
        block("date-version", "预售发货时间以当前商品页面标注为准，旧版说明不再生效。", "condition"),
    ], ["date-ding", "date-version"], ["date-wu", "date-old"], ["version_conflict", "hard_negative"]),
    family("freight-region", "寄到甘肃需要多少邮费？", "甘肃地区下单要另外付运费吗？", [
        block("freight-gansu", "甘肃地区首件运费15元，续件每件加收2元。", "relevant"),
        block("freight-zhejiang", "浙江地区首件免运费，续件免运费。", "hard_negative"),
        block("freight-xinjiang", "新疆部分偏远地址暂不配送，需以结算页可选地址为准。", "hard_negative"),
        block("freight-scope", "运费按收货省份及购买件数计算，不能将一个省份的包邮规则推广到全国。", "condition"),
    ], ["freight-gansu", "freight-scope"], ["freight-zhejiang", "freight-xinjiang"], ["scope", "hard_negative"]),
    family("freight-multiple-rows", "甘肃买两件运费怎么算？", "甘肃地区两件商品的首件和续件费用是多少？", [
        block("fee-first", "甘肃地区首件运费15元。", "relevant"),
        block("fee-extra", "甘肃地区每增加一件，续件运费增加2元。", "relevant"),
        block("fee-zhejiang", "浙江地区首件和续件运费均为0元。", "hard_negative"),
        block("fee-formula", "订单含两件时，总运费为首件费用加一件续件费用。", "context"),
    ], ["fee-first", "fee-extra", "fee-formula"], ["fee-zhejiang"], ["multi_evidence", "table_semantics"]),
    family("returns-condition", "拆封后还能退货吗？", "包装打开了是否仍符合退货条件？", [
        block("return-main", "商品完好且不影响二次销售时，可在订单页申请退货退款。", "relevant"),
        block("return-exception", "已拆封且影响二次销售的商品不适用上述退货条件；特殊商品以页面说明为准。", "relevant"),
        block("return-process", "申请提交后由工作人员审核，提交申请不代表退款已完成。", "condition"),
        block("return-near", "质量问题请在订单页提交售后申请并上传问题照片。", "hard_negative"),
    ], ["return-main", "return-exception"], ["return-near"], ["boundary_condition", "multi_evidence"]),
    family("return-process-vs-status", "申请了退款是不是已经退到账？", "提交售后申请后可以确认退款完成了吗？", [
        block("refund-status", "提交退款申请只代表申请已发起，不能据此判断退款到账。", "relevant"),
        block("refund-check", "退款进度与到账状态需以订单售后页面或平台实际状态为准。", "relevant"),
        block("refund-rule", "符合售后条件的申请由工作人员审核。", "context"),
        block("refund-near", "商家通常在现货付款后48小时内发货。", "hard_negative"),
    ], ["refund-status", "refund-check"], ["refund-near"], ["multi_evidence", "status_vs_policy"]),
    family("authenticity-scope", "所有收藏品都能保证保真吗？", "保真承诺适用于店里全部商品吗？", [
        block("auth-scope", "本店保真说明仅适用于商品详情页标注为纸币类的在售商品。", "relevant"),
        block("auth-proof", "纸币类商品如需鉴定材料，应以该商品详情页实际展示的信息为准。", "condition"),
        block("auth-other", "纪念册、收纳册及周边配件不属于上述纸币保真说明范围。", "condition"),
        block("auth-copy", "客服不得把单一品类的保真说明扩大为对所有收藏品作承诺。", "condition"),
    ], ["auth-scope", "auth-other", "auth-copy"], [], ["scope", "overgeneralization", "multi_evidence"]),
    family("invoice-type", "能开增值税专用发票吗？", "支持开专票还是只有普通发票？", [
        block("invoice-general", "本店可按订单实际支付金额开具电子普通发票。", "relevant"),
        block("invoice-special", "目前不支持开具增值税专用发票。", "relevant"),
        block("invoice-scope", "发票申请入口和抬头信息以订单页面可选项为准。", "condition"),
        block("invoice-near", "商品价格不包含买家账号可能获得的平台优惠券金额。", "hard_negative"),
    ], ["invoice-general", "invoice-special"], ["invoice-near"], ["multi_evidence", "hard_negative"]),
    family("warranty-condition", "拆封使用后还保修吗？", "商品使用过之后是否仍在保修范围？", [
        block("warranty-term", "电动工具主机自签收次日起保修12个月。", "relevant"),
        block("warranty-exclusion", "耗材、外观磨损和未经授权拆修造成的故障不在保修范围。", "relevant"),
        block("warranty-proof", "申请保修需提供订单信息和故障现象，最终以售后检测结论为准。", "condition"),
        block("warranty-other", "纸币类商品不适用电动工具主机保修政策。", "hard_negative"),
    ], ["warranty-term", "warranty-exclusion", "warranty-proof"], ["warranty-other"], ["boundary_condition", "scope", "multi_evidence"]),
    family("package-vs-display", "图片里的展示盒会一起发吗？", "商品主图上的盒子是否包含在套餐里？", [
        block("display-exclusion", "主图中的木质展示盒仅用于拍摄，不包含在基础商品套餐内。", "relevant"),
        block("display-optional", "展示盒可作为独立配件购买，是否可选以当前规格列表为准。", "relevant"),
        block("package-main", "基础套装包含3张纸币和1个透明保护袋。", "context"),
        block("package-near", "礼盒套装包含纸币、保护册和外包装礼盒。", "hard_negative"),
    ], ["display-exclusion", "display-optional"], ["package-near"], ["scope", "hard_negative"]),
    family("holiday-shipping", "春节期间还按48小时发货吗？", "节假日下单仍能在两天内发出吗？", [
        block("holiday-normal", "日常现货订单付款后48小时内发货。", "hard_negative"),
        block("holiday-notice", "春节期间的发货暂停及恢复时间以店铺公告为准，日常48小时规则不覆盖公告暂停期。", "relevant"),
        block("holiday-carrier", "恢复发货后，物流运输时间由承运商实际揽收和运输情况决定。", "condition"),
        block("holiday-presale", "预售商品仍按商品页面承诺日期发货。", "hard_negative"),
    ], ["holiday-notice"], ["holiday-normal", "holiday-presale"], ["boundary_condition", "time_scope"]),
    family("gift-threshold", "买两件有赠品吗？", "这个赠品是不是所有订单都送？", [
        block("gift-threshold", "订单实付满99元赠送收纳袋，每个订单限赠1个。", "relevant"),
        block("gift-exclusion", "赠品活动不与特价清仓商品同时参与，且赠品数量有限。", "relevant"),
        block("gift-near", "单件法国纸币甲当前拼单价8元。", "hard_negative"),
        block("gift-validity", "活动是否仍有效及订单是否满足条件，以结算页展示为准。", "condition"),
    ], ["gift-threshold", "gift-exclusion", "gift-validity"], ["gift-near"], ["multi_evidence", "conditions"]),
    family("coupon-price", "券后价是固定售价吗？", "不同买家看到的券后价格会一样吗？", [
        block("coupon-variation", "平台优惠券和补贴按账号、活动及下单条件变化，券后实付金额不是固定店铺售价。", "relevant"),
        block("coupon-base", "商品详情页当前规格拼单价为8元，单买价为10元。", "context"),
        block("coupon-near", "历史活动曾有满减券，不代表当前订单仍可使用。", "hard_negative"),
        block("coupon-reply", "答复固定售价时应区分商品标价与买家账号可用优惠。", "condition"),
    ], ["coupon-variation", "coupon-reply"], ["coupon-near"], ["scope", "time_scope"]),
    family("similar-product-scope", "纸币乙的规格和纸币丙一样吗？", "能不能把丙款的规格说明用于乙款？", [
        block("spec-yi", "法国纸币乙单张装为1张，套装为4张。", "relevant"),
        block("spec-bing", "法国纸币丙单张装为2张，套装为6张；不得将此规格套用到乙款。", "condition"),
        block("spec-binding", "规格事实必须按商品编号绑定，名称相近不代表规格相同。", "condition"),
        block("spec-old", "法国纸币乙旧包装曾为3张装，当前版本已调整为4张套装。", "hard_negative"),
    ], ["spec-yi", "spec-bing", "spec-binding"], ["spec-old"], ["hard_negative", "version_conflict"]),
    family("region-exception", "甘肃所有地址都包邮吗？", "甘肃偏远地区也能免运费吗？", [
        block("region-base", "甘肃省普通可配送地区首件运费15元。", "relevant"),
        block("region-exception", "甘肃部分偏远地址可能无法配送，是否可达以结算页地址校验为准。", "relevant"),
        block("region-zj", "浙江省普通地区当前首件免运费。", "hard_negative"),
        block("region-global", "省级运费规则不代表省内所有地址均可配送或免邮。", "condition"),
    ], ["region-base", "region-exception", "region-global"], ["region-zj"], ["boundary_condition", "scope"]),
    family("after-sales-return-fee", "退货运费谁承担？", "退货时寄回去的邮费由谁出？", [
        block("return-fee-rule", "非质量问题退货的寄回运费由买家承担，平台运费险是否赔付以理赔结果为准。", "relevant"),
        block("return-quality", "经核实属于商品质量问题时，按平台售后处理结果确定运费承担方式。", "relevant"),
        block("ship-fee", "甘肃地区新订单首件运费15元。", "hard_negative"),
        block("return-action", "客服不能仅凭买家描述承诺已获得运费险赔付。", "condition"),
    ], ["return-fee-rule", "return-quality", "return-action"], ["ship-fee"], ["multi_evidence", "policy_boundary"]),
    family("delivery-vs-arrival", "付款后48小时内能收到吗？", "48小时是送达还是商家发出？", [
        block("dispatch-term", "现货付款后48小时内由商家发出，指发货时限，不是买家签收时限。", "relevant"),
        block("arrival-term", "物流送达时间受承运商、收货地区和运输情况影响，店铺没有统一送达承诺。", "relevant"),
        block("presale-term", "预售商品按页面承诺日期发出，不适用现货48小时口径。", "condition"),
        block("arrival-near", "商品页面显示的预计到货时间可能随物流更新。", "context"),
    ], ["dispatch-term", "arrival-term"], ["presale-term"], ["semantic_paraphrase", "multi_evidence"]),
    family("no-answer-material", "这批纸币的纸张克重是多少？", "可以确认纸张具体多少克吗？", [
        block("material-thickness", "法国纸币甲商品资料未提供纸张克重数据。", "hard_negative"),
        block("material-size", "法国纸币甲尺寸为140毫米×70毫米。", "hard_negative"),
        block("material-other", "法国纸币乙材质说明为纸质印刷品，未标注克重。", "hard_negative"),
        block("material-rule", "没有资料支持的参数应说明暂未提供，不得从尺寸或材质推断克重。", "condition"),
    ], [], ["material-thickness", "material-size", "material-other"], ["no_answer", "abstention", "hard_negative"], ["material-rule"]),
    family("no-answer-refund-time", "这笔退款今晚几点到账？", "能保证退款今天几点到银行卡吗？", [
        block("refund-apply", "退款申请提交后由平台和支付渠道处理。", "hard_negative"),
        block("refund-estimate", "店铺资料未给出具体退款到账时间，不能承诺某一时刻到账。", "condition"),
        block("refund-order", "具体退款进度以订单售后页面显示为准。", "relevant"),
        block("shipping-near", "现货付款后48小时内发货。", "hard_negative"),
    ], [], ["refund-apply", "shipping-near"], ["no_exact_answer", "abstention"], ["refund-estimate", "refund-order"]),
    family("policy-scope-all-shops", "这条售后规则对所有店铺都适用吗？", "能把本店退换货说明直接当成平台统一规则吗？", [
        block("shop-policy", "本店商品完好且不影响二次销售时，可按订单页面指引申请退货。", "relevant"),
        block("platform-boundary", "该条为本店售后说明，不代表拼多多平台对所有店铺的统一规则。", "relevant"),
        block("platform-flow", "实际售后申请和审核状态以订单页面及平台处理结果为准。", "condition"),
        block("other-store", "其他店铺的售后承诺由各自店铺页面说明确定。", "hard_negative"),
    ], ["shop-policy", "platform-boundary", "platform-flow"], ["other-store"], ["scope", "multi_evidence"]),
    family("mixed-condition-shipping", "满两件包邮，但偏远地区也免吗？", "买两件时偏远地区是否仍然包邮？", [
        block("free-threshold", "订单购买同一活动商品满2件，普通可配送地区免首件运费。", "relevant"),
        block("remote-exclusion", "偏远地区附加运费不包含在上述免首件运费范围内，金额以结算页为准。", "relevant"),
        block("single-rule", "未达到2件时按收货地区运费表计算。", "condition"),
        block("other-promo", "另一款商品满3件赠送收纳袋，与包邮活动无关。", "hard_negative"),
    ], ["free-threshold", "remote-exclusion"], ["single-rule", "other-promo"], ["boundary_condition", "multi_evidence", "hard_negative"]),
    family("policy-conflict-version", "售后是7天还是15天？", "页面旧资料和新资料期限不一样，应该按哪个？", [
        block("return-old", "旧版售后说明：签收后7天内可申请退货。", "hard_negative"),
        block("return-current", "当前生效版本：符合商品完好等条件的订单，可在签收后15天内申请退货。", "relevant"),
        block("return-effective", "当前版本自2026年11月1日起生效，并替代旧版7天说明。", "relevant"),
        block("return-condition", "申请仍须满足商品状态要求，时间范围不等于无条件退货。", "condition"),
    ], ["return-current", "return-effective", "return-condition"], ["return-old"], ["version_conflict", "boundary_condition"]),
    family("spec-material-vs-authenticity", "保真说明能证明材质是银吗？", "纸币保真是否等于银材质保证？", [
        block("auth-statement", "店铺保真说明针对商品所标注的纸币品类，不代表金属含量或贵金属材质保证。", "relevant"),
        block("material-data", "法国纸币甲商品资料没有提供银含量或贵金属检测数据。", "relevant"),
        block("coin-material", "纪念币乙商品页面标注为铜合金材质，仅适用于乙款。", "hard_negative"),
        block("claim-limit", "不得从保真、收藏品名称或图片推断未标注的材质属性。", "condition"),
    ], ["auth-statement", "material-data", "claim-limit"], ["coin-material"], ["scope", "negative_inference", "multi_evidence"]),
    family("sku-price-stock-link", "套装有货吗，价格多少？", "套装规格的库存和拼单价分别是多少？", [
        block("sku-set", "商品甲的4张套装规格：拼单价19元，当前库存3套。", "relevant"),
        block("sku-single", "商品甲的单张规格：拼单价8元，当前库存0件。", "hard_negative"),
        block("sku-binding", "价格和库存必须对应同一个商品规格，不能把单张库存与套装价格拼接。", "condition"),
        block("sku-unrelated", "商品乙的套装规格拼单价16元，库存8套。", "hard_negative"),
    ], ["sku-set", "sku-binding"], ["sku-single", "sku-unrelated"], ["hard_negative", "entity_attribute_binding"]),
    family("promotion-stack", "优惠券和满减可以一起用吗？", "这两个优惠是否支持叠加？", [
        block("promo-stack", "店铺券与平台满减是否可叠加由平台结算规则决定，店铺不能保证每个账号均可同时使用。", "relevant"),
        block("promo-scope", "券的可用商品、门槛和有效期以买家账号优惠详情页为准。", "relevant"),
        block("promo-old", "去年双十一活动曾支持部分优惠叠加，已过活动期。", "hard_negative"),
        block("promo-price", "商品标价不包含买家账号专属优惠。", "condition"),
    ], ["promo-stack", "promo-scope"], ["promo-old"], ["time_scope", "multi_evidence"]),
    family("shipping-origin-multi", "商品从哪里发货，多久发出？", "发货地和商家发货时限分别是什么？", [
        block("origin", "法国纸币甲由浙江杭州仓发出。", "relevant"),
        block("dispatch", "法国纸币甲现货订单付款后48小时内发出。", "relevant"),
        block("arrival", "物流运输和到货时间取决于承运商及收货地址，未承诺固定到货天数。", "condition"),
        block("other-origin", "商品乙由广东仓发出，信息仅适用于乙款。", "hard_negative"),
    ], ["origin", "dispatch"], ["other-origin"], ["multi_evidence", "entity_scope"]),
    family("no-answer-country", "能保证寄到海外并在一周内到吗？", "海外地址是否支持七天送达？", [
        block("domestic-scope", "现有运费资料仅覆盖中国大陆省级地区，未说明海外配送服务。", "condition"),
        block("carrier-scope", "资料未提供海外承运方式或海外时效承诺。", "condition"),
        block("mainland", "中国大陆普通地区现货付款后48小时内由商家发出。", "hard_negative"),
        block("abstain", "超出已发布配送范围的问题应向买家说明暂无法确认，不得推测可送达或时效。", "condition"),
    ], [], ["mainland"], ["no_answer", "scope", "abstention"], ["domestic-scope", "carrier-scope", "abstain"]),
    family("table-size-bind", "单张装和套装各有多少库存？", "两种规格的库存分别是多少？", [
        block("single-stock", "商品丙｜单张装｜库存7件｜拼单价10元。", "relevant"),
        block("set-stock", "商品丙｜套装｜库存0件｜拼单价18元。", "relevant"),
        block("other-stock", "商品丁｜套装｜库存12件｜拼单价15元。", "hard_negative"),
        block("table-rule", "表格每行是独立规格记录，商品名、规格、库存和价格必须按行绑定。", "condition"),
    ], ["single-stock", "set-stock", "table-rule"], ["other-stock"], ["table_semantics", "multi_evidence", "hard_negative"]),
    family("delivery-time-vs-pickup", "付款后多久交给快递？", "48小时内是快递揽收还是物流送达？", [
        block("pickup-deadline", "现货订单付款后48小时内完成商家发货并交由快递揽收。", "relevant"),
        block("pickup-proof", "物流轨迹首次更新可能晚于实际交接时间，以承运商扫描记录为准。", "condition"),
        block("arrival-negative", "付款后48小时内送达并非店铺统一承诺。", "hard_negative"),
        block("presale-negative", "预售商品按页面承诺日期发货，不使用现货揽收时限。", "hard_negative"),
    ], ["pickup-deadline", "pickup-proof"], ["arrival-negative", "presale-negative"], ["semantic_paraphrase", "status_boundary"]),
    family("package-damage-claim", "收到破损商品要提供什么？", "包装或商品损坏后售后需要哪些材料？", [
        block("damage-photo", "收到商品破损时，请在订单售后页面提交申请并上传商品及外包装照片。", "relevant"),
        block("damage-review", "是否属于质量问题及具体处理方式以平台审核结果为准。", "relevant"),
        block("damage-promise", "客服不能在核实前承诺退款金额或赔偿结果。", "condition"),
        block("return-near", "普通退货申请须满足商品完好且不影响二次销售等条件。", "hard_negative"),
    ], ["damage-photo", "damage-review", "damage-promise"], ["return-near"], ["multi_evidence", "safety_boundary"]),
    family("exchange-size-scope", "规格选错了能换吗？", "买错规格后是否支持换成另一个规格？", [
        block("exchange-rule", "因买家选错规格申请换货，需先在订单售后页面提交申请并等待审核。", "relevant"),
        block("exchange-stock", "换货能否成功还取决于目标规格是否有库存，提交申请不代表已完成换货。", "relevant"),
        block("refund-rule", "退款申请与换货申请是不同的售后类型，应按订单页面可选项办理。", "condition"),
        block("quality-rule", "商品质量问题按平台售后审核流程处理。", "hard_negative"),
    ], ["exchange-rule", "exchange-stock", "refund-rule"], ["quality-rule"], ["multi_evidence", "scope"]),
    family("historical-rule-current", "以前的包邮活动现在还有效吗？", "旧公告里的免邮政策是否仍适用？", [
        block("old-free", "旧版活动公告：所有地区满2件包邮，活动截止日期为2026年10月31日。", "hard_negative"),
        block("current-freight", "当前运费按商品页面和收货地址计算，未发布全店统一包邮政策。", "relevant"),
        block("current-version", "旧版满件包邮活动已过期，不得作为当前订单的免邮依据。", "relevant"),
        block("checkout", "当前订单具体运费以结算页面显示为准。", "condition"),
    ], ["current-freight", "current-version", "checkout"], ["old-free"], ["version_conflict", "time_scope", "multi_evidence"]),
    family("delivery-address-limit", "可以送到新疆偏远乡镇吗？", "偏远乡镇地址是否一定能配送？", [
        block("remote-check", "新疆部分偏远乡镇可能无法配送，需在结算页输入完整地址校验。", "relevant"),
        block("remote-fee", "偏远地区如产生附加运费，以结算页计算结果为准。", "relevant"),
        block("ordinary-area", "新疆普通可配送地址的运费规则不能直接推定偏远乡镇可送达。", "condition"),
        block("other-region", "浙江普通地区当前首件免运费。", "hard_negative"),
    ], ["remote-check", "remote-fee", "ordinary-area"], ["other-region"], ["boundary_condition", "scope", "multi_evidence"]),
    family("size-attribute-no-answer", "这款纸币具体厚度是多少毫米？", "资料里有标注纸币厚度数值吗？", [
        block("size-width", "法国纸币甲商品资料标注尺寸为140毫米×70毫米。", "hard_negative"),
        block("size-thickness", "法国纸币甲现有资料未标注厚度数值。", "condition"),
        block("size-other", "法国纸币乙厚度资料同样未提供，不能套用到甲款。", "hard_negative"),
        block("size-abstain", "未提供的商品参数应说明资料暂缺，不得从图片或其他商品规格推算。", "condition"),
    ], [], ["size-width", "size-other"], ["no_answer", "abstention", "hard_negative"], ["size-thickness", "size-abstain"]),
    family("gift-stock-condition", "赠品没库存了还能保证送吗？", "活动页有赠品说明，是不是下单就一定有？", [
        block("gift-limited", "活动赠品数量有限，赠完即止；是否成功获得以结算页或订单赠品信息为准。", "relevant"),
        block("gift-threshold2", "订单实付满99元且商品参与活动时，符合条件的订单可获得收纳袋1个。", "relevant"),
        block("gift-guarantee", "商品详情曾展示赠品图片不代表当前库存充足或每笔订单均保证赠送。", "condition"),
        block("gift-price", "商品基础售价不包含赠品折算金额。", "hard_negative"),
    ], ["gift-limited", "gift-threshold2", "gift-guarantee"], ["gift-price"], ["conditions", "scope", "multi_evidence"]),
    family("delivery-fee-threshold", "买两件一定包邮吗？", "达到两件后所有地区都免运费吗？", [
        block("fee-threshold", "普通地区购买满2件免首件运费，偏远地区不参与该优惠。", "relevant"),
        block("fee-remote", "甘肃偏远地区首件运费15元，续件每件2元；满件数优惠不抵扣该地区运费。", "condition"),
        block("fee-zhejiang", "浙江地区购买满2件免首件运费。", "hard_negative"),
        block("fee-count", "免运费门槛按同一订单内符合活动的商品件数计算。", "context"),
    ], ["fee-threshold", "fee-remote", "fee-count"], ["fee-zhejiang"], ["multi_evidence", "region_exception", "hard_negative"]),
]


def build():
    rows = []
    dev_families = {
        item["family_id"] for index, item in enumerate(FAMILIES) if index % 5 < 3
    }
    for item in FAMILIES:
        split = "dev" if item["family_id"] in dev_families else "test"
        source_blocks = deepcopy(item["blocks"])
        probes = []
        if "boundary_condition" in item["tags"] and len(item["required_evidence"]) >= 2:
            required = item["required_evidence"][:2]
            by_id = {value["id"]: value for value in source_blocks}
            ordered = [by_id[value] for value in required]
            ordered.extend(value for value in source_blocks if value["id"] not in required)
            # Deliberately place a relevant clause pair near the 340-character
            # window step, so fixed windows can split the condition from its rule.
            preface = (
                "资料核对说明：商品名称相近不代表规格一致，商品主图也不一定包含全部展示道具。"
                "应先确认当前咨询对象，再按对应商品详情和适用规则查找。商品规则可能因款式、"
                "订单时间、收货地区和活动条件不同而变化；引用时应保留相关的生效时间、条件和"
                "例外，不可将一条规则扩大到未列明的对象。关于订单进度，以订单页面显示为准；"
                "关于商品参数，以当前商品资料为准；未提供的信息应明确说明暂未取得。"
            )
            while len(preface) < 360:
                preface += "不同店铺、商品和订单的资料应分别核对，不能把相似内容当成同一事实。"
            source_blocks = [block(f"preface-{item['family_id']}", preface, "context"), *ordered]
            probes.append({
                "anchor_evidence": required[0],
                "condition_evidence": required[1],
                "window_size_chars": 400,
                "window_step_chars": 340,
            })
        rendered = []
        cursor = 0
        for value in source_blocks:
            entry = {
                **value,
                "parent_id": f"doc-{item['family_id']}",
                "start": cursor,
                "end": cursor + len(value["text"]),
            }
            rendered.append(entry)
            cursor = entry["end"] + 2  # blocks are joined with two newlines
        for probe in probes:
            by_id = {value["id"]: value for value in rendered}
            if not (
                by_id[probe["anchor_evidence"]]["start"]
                < probe["window_size_chars"]
                < by_id[probe["condition_evidence"]]["end"]
            ):
                raise ValueError(f"BOUNDARY_PROBE_MISALIGNED:{item['family_id']}")
        docs = [{
            "document_id": f"doc-{item['family_id']}",
            "title": item["family_id"].replace("-", " "),
            "text": "\n\n".join(value["text"] for value in source_blocks),
            "blocks": rendered,
        }]
        handbook = deepcopy(SHOP_HANDBOOK)
        handbook["text"] = "\n\n".join(value["text"] for value in handbook["blocks"])
        cursor = 0
        for value in handbook["blocks"]:
            value.update({
                "parent_id": handbook["document_id"],
                "start": cursor,
                "end": cursor + len(value["text"]),
            })
            cursor = value["end"] + 2
        questions = [
            (item["query"], "short_direct", None),
            (item["paraphrase"], "short_paraphrase", None),
            (
                f"你好，我刚才看了商品页和客服说明还是没弄明白，{item['query']}。我问的是当前咨询的商品，麻烦结合适用范围和条件说一下，别把相似商品或旧规则混进来。",
                "long_contextual",
                None,
            ),
            (
                "那你按刚才说的这款，具体帮我确认一下可以吗？",
                "multi_turn_followup",
                [
                    {"role": "user", "content": item["query"]},
                    {"role": "assistant", "content": "我帮你核对一下当前商品和店铺资料。"},
                ],
            ),
            (
                f"我不是问别的款哈，就是现在正在看的这件。{item['paraphrase']}？如果资料没写清楚也请直接说，不要按常见情况猜。",
                "scope_and_abstention",
                None,
            ),
            (
                f"我在看商品详情准备下单，页面上有几个名字和规格比较接近，我怕把信息看串了。{item['query']} 麻烦按当前会话选中的商品和正在生效的资料核对，给我明确说一下；没有写到的内容也请直接指出，不用按常见情况推断。",
                "buyer_scenario",
                None,
            ),
            (
                f"补充一下，我问的是当前这件，不是前面看到的相似款。{item['query']}。我刚才翻了详情页还是没找到明确说明，能不能帮我把对应的规格、适用范围和限制一起核实下？如果资料里确实没有，请告诉我还缺什么信息。",
                "clarification_and_constraints",
                None,
            ),
        ]
        for index, (question, query_style, conversation_context) in enumerate(questions, 1):
            rows.append({
                "case_id": f"rc-{item['family_id']}-{index:02d}",
                "family_id": item["family_id"],
                "split": split,
                "scenario": item["family_id"],
                "question": question,
                "query_style": query_style,
                "conversation_context": conversation_context or [],
                "documents": [*docs, handbook],
                "required_evidence": item["required_evidence"],
                "forbidden_evidence": item["forbidden_evidence"],
                "abstention_evidence": item["abstention_evidence"],
                "answerable": bool(item["required_evidence"]),
                "tags": item["tags"],
                "boundary_probes": probes,
                "provenance": "synthetic_curated",
            })
    return rows


def main():
    rows = build()
    family_splits = {}
    for row in rows:
        prior = family_splits.setdefault(row["family_id"], row["split"])
        if prior != row["split"]:
            raise ValueError("FAMILY_SPLIT_LEAKAGE")
        block_ids = set()
        for doc in row["documents"]:
            for value in doc["blocks"]:
                if value["id"] in block_ids or doc["text"][value["start"] : value["end"]] != value["text"]:
                    raise ValueError(f"INVALID_BLOCK_OFFSETS:{row['case_id']}:{value['id']}")
                block_ids.add(value["id"])
        labels = row["required_evidence"] + row["forbidden_evidence"] + row["abstention_evidence"]
        if not set(labels) <= block_ids or len(labels) != len(set(labels)):
            raise ValueError(f"UNKNOWN_GOLD_EVIDENCE:{row['case_id']}")
    OUTPUT.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))
    digest = hashlib.sha256(OUTPUT.read_bytes()).hexdigest()
    print(f"Created {len(rows)} cases across {len(family_splits)} families; sha256={digest}")
    print(f"Development {sum(row['split'] == 'dev' for row in rows)}; test {sum(row['split'] == 'test' for row in rows)}")


if __name__ == "__main__":
    main()
