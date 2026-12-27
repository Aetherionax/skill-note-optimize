# 普通源码不参与候选检查

下面的代码块是普通编程语言源码，不是配置或命令行清单，不应因为出现按键形式的内容就被当作未解释术语。

```java
public class ConfigDemo {
    private String environment = "production";
    public static void main(String[] args) {
        System.out.println("--dry-run environment ports healthcheck");
    }
}
```

```python
config = {"environment": "production", "ports": [8080], "healthcheck": True}

def describe(name="demo"):
    return f"{name}:{config['environment']}"
```
