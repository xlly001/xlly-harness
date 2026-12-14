# goal-realroot 单跑原始输出

> 原日志：`goal-realroot.log`；SHA256：`07DB10E58B41FF49D7156CEEE41768718087F5C75442D695F2F51256CBD2D87F`。未设置 XLLY_DATA，使用便携根现有配置。

```text
== 1. limits() 是动态读，不是快照 ==
  [ok] guard.max_steps 跟随 -> 777
  [ok] guard.max_step_tokens 跟随 
  [ok] policy.step_token_budget 跟随 -> 654321

== 2. config.apply([agent]) -> guard/policy ==
  [ok] max_steps -> 66
  [ok] max_tokens -> 88888
  [ok] max_seconds -> 111
  [ok] max_consec_fails 
  [ok] max_step_tokens 
  [ok] retry_tokens 
  [ok] reroute_min_tokens 
  [ok] policy.step_token_budget -> 99999

== 3. 0 / 负数回退默认 ==
  [ok] 0 -> 默认 200 -> 200
  [ok] 负数 -> 默认 125000 -> 125000

== 4. 预算自洽性校验 ==
  [ok] 单步>全局 能被检测出来 -> 单步预算 2000000 大于全局熔断 500000：单步闸永远不会先触
  [ok] 正常配置不误报 -> 无问题
  [ok] 重试>单步 能被检测 

== 5. 完整启动链路（load -> apply -> apply_preset）==
  预设 'max'：apply 阶段全局=500,000，preset 之后全局=5,000,000
  [ok] apply_preset 能改变全局熔断（说明这步不能漏） -> 5,000,000 >= 500,000
  [ok] 完整链路下预算自洽 -> 无问题
  [ok] 单步预算不超过全局熔断 -> 125,000 <= 5,000,000

结果: 19 通过 / 0 失败

```