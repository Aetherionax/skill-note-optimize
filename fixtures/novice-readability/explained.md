# 已解释的可读配置样例

`services` 是顶层键，`networks` 也是顶层键。`web` 与 `db` 是两个服务名；`image` 指定镜像，`environment` 列出环境变量，`APP_MODE` 是应用读取的模式，`TZ` 指定时区，`ports` 映射端口，`healthcheck` 定义健康检查，`test` 是健康检查列表，`CMD-SHELL` 表示由 shell 执行后面的命令，`$$` 把 `$` 原样交给容器，`interval`、`timeout`、`retries` 分别是检查间隔、超时和重试次数；`depends_on` 声明依赖，`db` 是被依赖的服务，`condition` 是依赖条件，`service_healthy` 表示等待服务健康；`default` 是默认网络。

命令行里，`--target` 选择目标环境，`--dry-run` 只推演不执行，`--registry` 指定镜像仓库，`$DEPLOY_REGISTRY` 提供仓库地址，`RELEASE_CHANNEL` 指定发布渠道。

```yaml
services:
  web:
    image: demo/web:1.0
    environment:
      - APP_MODE=production
      - TZ=UTC
    ports:
      - "8080:80"
    healthcheck:
      test: ["CMD-SHELL", "$$APP_MODE"]
      interval: 30s
      timeout: 3s
      retries: 3
    depends_on:
      db:
        condition: service_healthy
  db:
    image: demo/db:1.0
networks:
  default: {}
```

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

`server`、`database`、`cache` 是配置节名；`listen` 指定监听端口，`tls` 是传输层安全配置节，`enabled` 表示启用；`host` 是数据库主机，`pool_size` 是连接池大小，`backend` 是缓存后端，`redis` 是这里选用的缓存程序，`ttl_seconds` 是缓存条目的过期秒数。
