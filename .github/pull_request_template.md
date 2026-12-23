<!--
中文或英文任选，删除不适用的部分。Write in Chinese or English and remove sections that do not apply.
Structure inspired by https://github.com/wess09/AzurPilot/blob/master/.github/PULL_REQUEST_TEMPLATE.md
-->

## 改动与原因 / Summary

<!-- 关联 Issue（如有），说明原来的问题、改动和预期效果。
Link any related issue and explain the problem, the change and the intended outcome. -->

## 验证环境 / Test environment

<!-- 涉及兼容性时，请注明出问题的组合和对照环境。远程部署区分桌面端与运行主机。
For compatibility fixes, include the failing and working setups. Distinguish the desktop from the execution host. -->

- 系统与 CPU 架构 / OS and CPU architecture
- 模拟器、Android 镜像与无渲染组件版本 / Emulator, Android image and headless component versions
- 客户端、区服、ALAS 版本与任务 / Game client, region, ALAS version and task

## 验证方法与结果 / Verification

<!-- 请区分离线测试、留存数据回放和实机验证。未验证的部分请直接说明。
Separate offline tests, recorded replays and live runs. State what you could not verify. -->

- 复现步骤或测试命令 / Reproduction steps or test commands
- 修改前后结果 / Results before and after
- 未覆盖的环境、风险与回退方法 / Untested setups, risks and rollback

<!-- 可附脱敏的错误片段、WebUI 对比图或状态变化。请勿粘贴完整日志和配置。
Optional evidence includes redacted errors, WebUI comparisons or game state changes. Omit raw logs and full configs. -->

## 提交前检查 / Checklist

- [ ] 已检查改动和附件，未包含账号、凭据、设备标识或游戏资源。I checked the diff and attachments for account data, secrets, device IDs and game assets.
- [ ] 如涉及游戏操作，已核对目标、阻挡与操作后的状态，未引入截图、OCR 或猜坐标的后备路径。For game actions, I checked targets, blockers and outcomes without adding screenshot, OCR or guessed-coordinate fallbacks.
- [ ] 如涉及上游补丁或支持范围，已同步相关清单、校验值、验证记录和文档。For patch or support changes, I updated the relevant manifests, hashes, evidence and docs.
