# TESTING.md

## 目标
验证 EasyHermes 全流程：
1. Onboarding 提交
2. Stripe 测试支付
3. Webhook 触发 profile 创建
4. 状态查询
5. 取消订阅并自动清理 profile

---

## 1) 本地启动

```bash
cd C:/Users/Administrator/Desktop/算命软件/easyhermes-saas
copy .env.example .env
```

编辑 `.env` 至少配置：

- `STRIPE_SECRET_KEY=sk_test_...`
- `STRIPE_WEBHOOK_SECRET=whsec_...`
- `STRIPE_PRICE_BASIC=price_...`
- `STRIPE_PRICE_PRO=price_...`
- `MODAL_APP_NAME=easyhermes-modal`
- `MODAL_ENVIRONMENT_NAME=main`
- `FRONTEND_BASE_URL=http://localhost:8080`

启动 API：

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8080 --reload
```

打开接口文档：
- [http://localhost:8080/docs](http://localhost:8080/docs)

打开前端页：
- [http://localhost:8080/frontend/index.html](http://localhost:8080/frontend/index.html)

---

## 2) Stripe Test Mode 全流程

### A. 启动 Stripe CLI 转发 webhook

```bash
stripe listen --forward-to http://localhost:8080/api/v1/billing/webhook
```

复制输出中的 `whsec_...` 到 `.env` 的 `STRIPE_WEBHOOK_SECRET`。

### B. 在前端执行开通

1. 输入邮箱、套餐、Telegram Token、LLM Key、默认模型。
2. 点击“立即开通”。
3. 跳转 Stripe Checkout（测试卡：`4242 4242 4242 4242`）。
4. 支付后回跳 `?view=success` 页面。

### C. 验证 Profile 创建

```bash
curl "http://localhost:8080/api/v1/billing/status?user_id=user@example.com"
```

预期：
- `subscription.status` 为 `active`
- `profiles` 至少有 1 条
- `profiles[0].status` 为 `running`

---

## 3) 手动触发 Stripe 测试事件

### 触发 checkout.session.completed

```bash
stripe trigger checkout.session.completed
```

> 注意：默认 trigger 不含业务 metadata。建议优先走真实测试支付路径验证自动建档。

### 触发 subscription 删除

```bash
stripe trigger customer.subscription.deleted
```

然后检查：

```bash
curl "http://localhost:8080/api/v1/billing/status?user_id=user@example.com"
```

预期：
- 订阅状态变更为 canceled/相关状态
- profile 被自动归档/删除（取决于配置）

---

## 4) 纯 API 测试（curl）

### 4.1 提交 onboarding（创建 checkout）

```bash
curl -X POST http://localhost:8080/api/v1/onboarding/submit \
  -H "Content-Type: application/json" \
  -d "{\"email\":\"user@example.com\",\"plan\":\"basic\",\"telegram_bot_token\":\"123456:ABCDEF\",\"default_llm_key\":\"sk-test\",\"default_model\":\"anthropic/claude-sonnet-4\"}"
```

返回 `checkout_url` 后，用浏览器打开完成支付。

### 4.2 查询 profile 列表

```bash
curl "http://localhost:8080/api/v1/profiles?user_id=user@example.com"
```

### 4.3 查询 profile 状态

```bash
curl "http://localhost:8080/api/v1/profiles/<profile_name>/status"
```

### 4.4 一键取消订阅

```bash
curl -X POST http://localhost:8080/api/v1/billing/cancel \
  -H "Content-Type: application/json" \
  -d "{\"user_id\":\"user@example.com\"}"
```

---

## 5) 常见问题排查

### 问题：Webhook 400 invalid stripe signature
- 检查 `STRIPE_WEBHOOK_SECRET` 是否与 `stripe listen` 输出一致。
- 确保请求路径是 `/api/v1/billing/webhook`。

### 问题：支付成功但没创建 profile
- 查 `onboarding_config_id` 是否被写入 metadata。
- 查 webhook 日志是否走到 `checkout.session.completed`。
- 检查 Modal 函数是否已 deploy，`MODAL_APP_NAME`/环境名是否正确。

### 问题：Profile 创建失败（modal create profile failed）
- 检查 Modal volume 是否存在：`easyhermes-profiles`。
- 检查 Hermes 命令在 Modal 镜像内可执行。
- 检查 telegram token / llm key 是否为空。

### 问题：取消订阅未清理 profile
- 确认 webhook 收到 `customer.subscription.deleted/paused/updated`。
- 确认 DB 中能通过 `stripe_subscription_id` 回查到 user。
- 手动调用 `/api/v1/billing/cancel` 验证清理逻辑。

---

## 6) 推荐测试顺序
1. `/health`
2. `/api/v1/onboarding/submit`
3. Stripe 测试支付
4. `/api/v1/billing/status`
5. `/api/v1/profiles/{name}/status`
6. `/api/v1/billing/cancel`
