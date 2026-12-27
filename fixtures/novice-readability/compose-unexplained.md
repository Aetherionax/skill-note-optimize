# Compose 服务配置审查样例

这个样例复现“只解释最外层键”的缺陷。正文只解释了 `services` 和 `networks` 是顶层键，没有逐项解释服务内部的字段、枚举值和变量名。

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
