package com.pddcopilot.core.api;

import com.pddcopilot.core.service.DataLifecycleService;
import jakarta.validation.Valid;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import java.util.Map;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/internal/v1/ops/data-lifecycle")
public class DataLifecycleController {
  public record Policy(@NotBlank String category, boolean enabled, @Min(1) @Max(3650) int retention_days) {}

  private final DataLifecycleService lifecycle;

  public DataLifecycleController(DataLifecycleService lifecycle) {
    this.lifecycle = lifecycle;
  }

  @GetMapping
  Object overview() {
    return lifecycle.overview();
  }

  @PutMapping("/policy")
  Object policy(@Valid @RequestBody Policy input) {
    return lifecycle.updatePolicy(input.category(), input.enabled(), input.retention_days());
  }

  @GetMapping("/{category}/preview")
  Object preview(@PathVariable String category) {
    return lifecycle.preview(category);
  }

  @PostMapping("/{category}/run")
  Object run(@PathVariable String category) {
    return lifecycle.run(category, "manual");
  }
}
