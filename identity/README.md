# 本机统一登录与权限

网关使用 Keycloak 登录。用户访问 `http://127.0.0.1:8088/?view=recovery` 时，网关发起 OIDC 授权码登录并校验 PKCE。登录完成后，同一个网关会话可以访问航班服务和恢复服务。两个服务分别校验访问令牌的签名、签发方、有效期和 `airline-api` 受众，再按角色授权。

## 启动本机身份服务

设置 `AIRLINE_OIDC_GATEWAY_SECRET`、`AIRLINE_OIDC_RECOVERY_SECRET` 两个独立客户端密钥，以及 `AIRLINE_DEMO_VIEWER_PASSWORD`、`AIRLINE_DEMO_OPERATOR_PASSWORD`、`AIRLINE_DEMO_REVIEWER_PASSWORD` 三个演练密码。首次启动按这些值导入 `airline` 域和三个演练账号。配置用于本机演练。

```powershell
docker compose -f identity/compose.yaml up -d
```

为网关、航班服务和恢复服务设置 `AIRLINE_OIDC_ISSUER=http://127.0.0.1:8180/realms/airline`，再按各自运行说明启动。网关需继承 `AIRLINE_OIDC_GATEWAY_SECRET`。恢复服务需设置以下变量。

| 配置 | 用途 |
| --- | --- |
| `AIRLINE_OIDC_RECOVERY_SECRET` | 恢复服务调用航班服务时获取服务令牌。 |
| `AIRLINE_OIDC_TOKEN_ENDPOINT` | 本机值为 `http://127.0.0.1:8180/realms/airline/protocol/openid-connect/token`。 |
| `AIRLINE_FLIGHT_SERVICE_URL` | 航班服务直连地址，例如 `http://127.0.0.1:8081`。 |

常规本机运行可将 `AIRLINE_OIDC_ISSUER` 留空，沿用现有认证配置。OIDC 模式下的航班导入工具可从 `AIRLINE_ACCESS_TOKEN` 读取调用方已有的访问令牌。

## 权限与留痕

| 演练账号 | 权限 |
| --- | --- |
| `viewer` | 查询航班、案例、方案证据和回执。 |
| `operator` | 查询、导入、变更航班状态、新建或重跑案例、应用已确认方案。 |
| `reviewer` | 查询、确认或驳回候选方案。 |
| 恢复服务账号 | 核对航班绑定，向航班服务提交已确认的演练方案。 |

审核记录和航班状态历史保存令牌的主体标识。首次提交应用请求的身份和方案版本可在 `GET /api/recovery/cases/{id}/application-request` 查询。已有回执仍可查询。

网关将访问令牌保存在当前进程，浏览器持有本机的 HttpOnly 会话 Cookie。网关重启或会话到期后，访问系统主页会重新进入登录流程。`POST /__gateway/logout` 清除网关会话，Keycloak 登录状态独立管理。

身份服务部署和 JWT 校验细节见 [Keycloak 容器配置](https://www.keycloak.org/server/containers)和 [Spring Security Resource Server](https://docs.spring.io/spring-security/reference/6.5/servlet/oauth2/resource-server/jwt.html)。
