# AI 视频提示词库维护

唯一数据源是 `publications/research/ai-video/catalog.json`。一条记录对应一个成片，不按提示词数计作品数。只发布此目录的 JSON 与生成的 HTML，不上传视频、参考图、凭据、临时签名链接或原始工作文件。

## 收录和核对

1. 只用可公开访问的原始作品页、官方示例或研究者发布的数据。核对同一条目中的原词、生成模型与成片；涉及多轮编辑、参考图、工作流或扩写词时，区分实际输入和仅用于展示的说明。只写来源明确给出的版本与参数。
2. 打开原站结果，检查关键帧、动作、构图和声音等是否与提示词匹配。保存准确的原文位置、配对依据、来源日期与核查日期；直接媒体保存 SHA-256。视频、动图、带播放器的作品页分别标记。看不清对应关系、登录后才能访问或核查失败的样例不新增。
3. 保留已有记录的稳定 ID。按成片 URL 和内容摘要去重。同词不同成片可分别列出，不把转载算作新作品。原链接失效时核对作者发布的替代链接，不凭画面猜测原词或模型。
4. `licensed` 仅收许可允许转载、逐字核准并附署名与许可链接的原词。需要随附完整许可的，在 `notices` 保留原始版权与许可声明并以 `noticeId` 关联。`source-only` 只给可定位的原文链接，不填 `prompt`，不在其他字段变相转录。`excerpt` 只用于合规短引，不得伪装全文。写法拆解是本站分析，与原词分列。
5. 字段和枚举以 `scripts/video_library.py` 为准。先审查 JSON 差异，再将 `updatedAt` 同步至本批实际最新的 `checkedAt` 或 `realismCheckedAt` 和 `data/workbench-catalog.json` 中的两个专栏入口。条目增减不改变工作台成果总数。按仓库规则更新版本、总库工作台版本及变更日志。

## 制作分工

1. `mydotwork.ai-video.v2` 保留旧记录与 ID。普通视频模型作品的 `model` 只记实际成片模型。首次加入助手或代码条目时，旧 v1 的目录升级为 v2；禁止给旧记录补推未核验的助手。
2. 原作者明确证实由某助手撰写、且实际用于所链接的视频时，分别写 `assistant`、`assistantRole: prompt-author` 和真实成片的 `model`。只在作者明确给出具体版本时加 `assistantModel`。灵感参考、没交给生成器的提示词草稿、无法区分的选择或没有相配成片的提示词不收录。
3. 对通过 Remotion、HTML Canvas 等工具渲染的代码作品，用 `type: code-render`，明确 `assistant` 与 `renderer`，有来源再写 `assistantModel`，不填 `model`。需核对交给助手的原始任务提示和相应成片，不把软件名称或编码代理称为原生视频模型。仅旁白、构想、脚本或剪辑使用助手，不能据此认定它生成了画面。

4. 助手接收的是整片任务并调用外部生成模型时，用 `assistantRole: director`；来源链接指向给助手的原始任务，不能据此说已核对每一镜头实际提交的生成词。

## 极像实拍

1. 在原有条目上同时填写 `realismNote` 和 `realismCheckedAt`（ISO 日期），保留初次核对来源的 `checkedAt`。不重复收录，不以普通标签代替画面复核。检索入口为 `?style=realism`，可接 `#clip-作品ID`。
2. 查验原片多个时点，记录光影、材质、动作、遮挡等可辨认的细节。单帧、标题或提示词中的 realistic 不足以入选。画面观感不代表通过人眼盲测或任何平台的识别测试。
3. 保留模型、助手和渲染器各自的角色与原词权限。动图仍标明动图。新增后核对桌面与手机的交叉筛选、深链恢复、清空筛选和来源权限。

## 从仓库根目录生成并核验

```sh
python scripts/video_library.py
git diff -- publications/research/ai-video
```

核对生成页面后，将命令打印的两行 SHA-256 **替换** `scripts/build_publications.py` 中同路径的两行，不追加重复条目。不要手改生成页面，也不要跳过哈希校验。然后执行：

```sh
python scripts/build.py && python scripts/validate.py && python scripts/check_creator.py &&
node scripts/test_dashboard.cjs && node scripts/test_catalog.cjs &&
node scripts/test_appearance_boot.cjs && node scripts/test_status.cjs &&
node scripts/test_publication.cjs && python scripts/test_public_output.py &&
python scripts/test_creator_build.py && git diff --check
```

桌面与手机检查工作台入口、筛选、单条深链、上一条/下一条、同词对照、原词复制和许可页。来源限定项不得显示复制按钮。页面加载不得自动请求第三方资源。审查只包含本次增量后，沿用既有 Pages 流程；核对部署提交以及线上 HTML、JSON 字节哈希与本地一致，再确认发布。
