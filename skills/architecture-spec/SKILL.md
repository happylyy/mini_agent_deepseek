---
name: architecture-spec
description: 当需要撰写架构方案或编写代码时使用。规定单文件 HTML 技术栈、代码结构、公共模块复用和安全红线——研发、测试、运维的技术规范都在这里。
---

# 架构规范（architecture-spec）

本 skill 有两个用途：**架构阶段**产出 `{需求名}.arch.md`；**编码阶段**写代码必须遵守同一套规范。

## 用途一：架构阶段产出 arch 方案

`{需求名}.arch.md`（Markdown），写入 workspace。流程：

1. 读齐 `{需求名}.prd.md` 和 `{需求名}.design.html`
2. 按固定结构写：页面实现映射（页面ID → 实现方式）→ 核心实体/模块 → 需求→前端能力映射 → 外部系统调用契约 → 安全与风控（前端侧）→ 测试计划
3. 技术栈是锁定的（见下），选型对比只在规范允许的范围内做——禁止提出规范外的技术

## 用途二：编码阶段写代码

代码写到 `workspace/src/`，**单文件 HTML**（一个 .html 内含 style+script，双击可跑）。核心决策：零构建、零依赖、纯原生（HTML5 + Canvas 2D + ES6+）——禁 npm 包、禁外部库。

## 硬规则（违反即返工）

1. `<script>` 按「公共模块 → 实体类 → 游戏逻辑 → 入口」分区，IIFE/Class 封装，禁止全局变量；超 500 行必须严格分区
2. 游戏循环必须用 `requestAnimationFrame`，**禁止 setInterval/setTimeout**
3. **客户端不直接计算最终奖励**——只展示预估，最终结果服务端定（防篡改）
4. 奖励请求走 `ScoreReporter.submit()`，禁止直接调 fetch；公共模块（Collision/ScoreReporter/Tracker/Utils）必须复用，禁止重写
5. 用户输入禁止直接拼 `innerHTML`，必须 escapeHtml 转义（防 XSS）
6. 禁止写死色值/字号/间距/圆角——必须引用设计 Token（CSS 变量）
7. 异步调用必须 try/catch；错误映射为用户友好文案；网络错误重试 3 次（1s/2s/4s）
8. 生产环境无 console.log；禁存敏感信息到 localStorage

## 细节查哪里

性能基线、存储规范、部署规范、测试分层模板、代码审查清单全文，用 read_skill_resource 读本 skill 的 `arch.md`。
