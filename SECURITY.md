# Security Policy

## Supported version

当前维护版本为 1.3.x。

## Reporting a vulnerability

请不要在公开 Issue 中披露未修复的漏洞。通过 GitHub 仓库的 Security Advisory 私下提交，
并提供影响版本、复现步骤、预期影响和建议修复方式。维护者确认前请勿公开利用代码或真实数据。

## Deployment boundary

LiveCV 默认是本地单用户应用：

- 没有内置登录和多租户对象级授权；
- 模型 API Key 存在本地 SQLite，不是 KMS/系统钥匙串；
- `X-LiveCV-Principal` 仅供可信身份网关注入；
- Docker 默认绑定 `127.0.0.1`。

公网或多人部署必须在前方增加经过验证的身份网关，保护模型设置与责任接口，限制网络出口，
并配置 Secret Manager、TLS、速率限制、备份与数据删除策略。

## Sensitive data

不要提交真实简历、录音、数据库、`.env`、API Key、责任目录、本地密钥、日志或测试导出。
