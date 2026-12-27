# 通用配置与命令行审查样例

这个样例与 Docker 无关。正文只解释了 `server` 和 `database` 两个名字，没有逐项解释其余配置键、命令选项和环境变量。

```yaml
server:
  listen: 8443
  tls:
    enabled: true
```

```toml
[database]
host = "db.internal"
pool_size = 8
```

```ini
[cache]
backend = redis
ttl_seconds = 600
```

```bash
deploy --target staging --dry-run --registry "$DEPLOY_REGISTRY"
export RELEASE_CHANNEL=canary
```
