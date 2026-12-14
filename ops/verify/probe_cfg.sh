#!/data/data/com.termux/files/usr/bin/sh
export HOME=/data/data/com.termux/files/home
echo "== config.toml 里模型参数相关字段 =="
grep -nE 'temperature|top_p|max_tokens|freq|presence|seed|effort|preset|ctx_window|out_cap' $HOME/.xlly_harness/config.toml
echo
echo "== [model]/[agent] 段完整内容（脱敏 key）=="
sed 's/\(key\|token\|secret\)[a-z_]* *=.*/\1 = ***/I' $HOME/.xlly_harness/config.toml | head -n 80
