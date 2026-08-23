# Contributing

感谢参与 LiveCV。

## 开发流程

1. Fork 仓库并从最新主分支创建功能分支。
2. 保持改动聚焦，不提交 `.env`、数据库、日志、简历或构建产物。
3. 为行为变化补充测试。
4. 提交前执行：

```bash
cd backend
python -m pytest -q
python -m ruff check app tests valid_agent

cd ../web
npm ci
npm run typecheck
npm run build
```

## 代码约定

- Python 支持 3.10+，使用 Ruff 配置中的规则和 100 字符行宽。
- TypeScript 开启 strict，不使用无必要的 `any`。
- 数据查询必须保留候选人隔离条件。
- 新的模型 Provider 必须包含超时、错误降级、密钥脱敏和契约测试。
- 用户可见的诊断轨迹应描述可核查步骤，不应伪装成模型隐藏思维链。

## Pull Request

PR 请说明问题、解决方案、验证结果、数据兼容性和安全影响。涉及 UI 时建议附桌面与移动端截图。
