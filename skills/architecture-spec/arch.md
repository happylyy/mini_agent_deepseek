# 架构规范（arch.md · 最小核心版）

> 定位：前端技术宪法。所有代码必须遵守本规范。
> 核心决策：**单文件 HTML 方案，零构建工具，纯原生技术栈（HTML5 + Canvas 2D + ES6+）**。
> 本版为最小核心版：保留核心决策、硬规则和红线；完整版见团队原始规范。
> 【原则】= 技术栈怎么变都要守；【实现】= 当前单文件方案下的做法。

## 一、核心决策与理由（ADR 摘要）

| 决策 | 理由 |
|------|------|
| 单文件 HTML（一个 .html 内含 style+script） | 活动多（每年 30-50 个）、生命周期短（1-4 周）——部署极简（单文件直传 CDN），新人秒懂 |
| 零构建、零依赖（禁 npm 包） | 构建工具的成本高于收益；源码即产物，设计师也能改 |
| Canvas 2D 渲染 | 像素级控制、精确碰撞检测、小游戏 60fps 无压力 |
| **客户端不直接计算最终奖励** | 曾发生用户改客户端代码伪造积分——客户端只展示预估，最终奖励由服务端计算校验 |

## 二、单文件结构约定【实现】

- 每个活动独立一个 `.html` 文件，命名 `{年份}-{活动名}.html`
- `<script>` 内按「**公共模块 → 实体类 → 游戏逻辑 → 入口**」顺序分区，每区用注释分隔（`// ===== 实体类区 =====`）
- 用 IIFE/Class 封装，禁止全局作用域声明变量；模块通过 `window.XXX` 暴露
- 单文件超过 500 行必须严格分区，禁止无结构堆叠
- 大小限制：单文件 HTML（不含图片）≤ 100KB，图片总量 ≤ 200KB
- `<style>` 按「CSS 变量 → 全局 → 页面 → 组件」组织；Token 定义在 `:root`

## 三、游戏循环【原则】

- 必须用 `requestAnimationFrame`，**禁止 setInterval/setTimeout 做游戏循环**
- 标准循环：`update(dt)` → `render(ctx)` → `requestAnimationFrame(loop)`
- 性能基线：稳定 60fps、单帧 < 16.6ms、首屏 < 3s（3G）、无内存泄漏
- 优化 checklist：对象池复用粒子（禁止每帧 new）、图片预加载完再启动、暂停时停 update 只 render

## 四、公共模块（必须复用，禁止重写）【原则】

| 模块 | 职责 | 关键接口 |
|------|------|---------|
| `Collision` | 碰撞检测 | `rectRect / circleRect / circleCircle` |
| `ScoreReporter` | 奖励发放请求 | `submit(userId, points, source, sourceId)` |
| `Tracker` | 数据埋点 | `track(eventType, payload)` |
| `Utils` | 通用工具 | `escapeHtml / generateUUID / throttle` |

规则：奖励请求必须走 `ScoreReporter.submit()`，**禁止直接调 fetch**；网络失败进异步补偿队列，禁止静默失败。

## 五、安全编码【原则】

1. 客户端只展示预估奖励，最终奖励服务端算（红线）
2. 用户输入禁止直接拼 `innerHTML`，必须 `Utils.escapeHtml()` 转义（防 XSS）
3. 从 URL 参数、storage 读的数据，用前必须校验类型和范围
4. 所有资源必须来自可信 CDN 域名，禁止加载外部资源

## 六、本地存储【原则】

- 可存：游戏进度、最高分、会话 ID（localStorage/sessionStorage）
- 禁存：密码、token、支付信息、可篡改后伪造奖励的数据
- 读取做版本兼容处理；写入前校验类型范围

## 七、错误处理【原则】

- 所有异步调用必须 try/catch，禁止裸抛
- 错误必须映射为用户友好文案（"网络有点忙，正在重试…"），禁止暴露技术错误
- 网络错误自动重试 3 次（间隔 1s、2s、4s），失败后异步补偿或提示稍后查看
- 所有错误通过 `Tracker` 上报

## 八、接口调用【原则】

- 统一响应格式 `{ success, data, errorCode, message }`
- 超时统一 5 秒；所有调用携带 `source` 活动标识
- 用户身份从主站注入的 `window.__site_user_id__` 获取，禁止操作 cookie

## 九、部署与测试【原则】

- 部署：源码即产物，单文件直传 CDN；`.html` 不缓存或缓存 5 分钟
- 测试分层：单元自测（内联断言）→ 状态机测试 → 输入/持久化测试 → 性能 → 集成 → 兼容性 → 安全
- 必过项：GWT 验收全部通过、刷新后状态可恢复、尝试篡改客户端伪造奖励（必须失败）、生产环境无 console.log

## 十、代码规范【实现】

- 命名：类 PascalCase、方法 camelCase、常量 UPPER_SNAKE_CASE、私有方法下划线前缀
- 注释说明**为什么**，不描述**是什么**
- **禁止写死色值/字号/间距/圆角**——必须引用设计 Token（CSS 变量）

## 十一、红线清单（禁止事项）

1. 禁止引入 npm 包或未经审批的外部库
2. 禁止写死色值，必须引用设计 Token
3. 禁止重写公共模块（Collision/ScoreReporter/Tracker/Utils）
4. 禁止游戏循环用 setInterval/setTimeout
5. 禁止客户端直接计算最终奖励
6. 禁止用户输入直接拼 innerHTML
7. 禁止生产环境输出 console.log
8. 禁止加载非可信域名的外部资源
9. 禁止单文件无分区堆叠
10. 禁止客户端存储敏感信息或可篡改的奖励数据
