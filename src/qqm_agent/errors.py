"""Stable JSON error codes and corresponding process exit codes."""

ERRORS = {
    "MEMORY_UNAVAILABLE": (7, "无法读写本机音乐记忆", "请检查本地用户目录权限和可用空间"),
    "INVALID_ARGUMENT": (2, "参数无效", "运行 qqm schema 查看命令与参数约束"),
    "TRACK_NOT_FOUND": (3, "未找到对应的歌曲", "检查歌曲 ID 或 MID"),
    "TRACK_SELECTION_REQUIRED": (3, "需要确认是哪一个录音版本", "从候选中选定 MID，或在 QQ 音乐官方页面搜索"),
    "LYRIC_UNAVAILABLE": (3, "这个版本没有可用的明文 LRC", "在官方客户端查看歌词或换一个歌曲版本"),
    "AUTH_REQUIRED": (4, "曲库要求登录或安全验证", "运行 qqm auth qr-start 由本人扫码，或用官方渠道查歌。已知 MID 可直接用 qqm song link"),
    "AUTH_STORAGE_UNAVAILABLE": (7, "当前平台无法使用 Windows DPAPI", "在登录的 Windows 用户账户下完成扫码"),
    "AUTH_STORAGE_ERROR": (7, "无法读取或保存本地受保护的登录状态", "检查本机权限。必要时运行 qqm auth logout 清理本地状态"),
    "AUTH_BUSY": (7, "正在进行另一项 QQ 音乐账号操作", "待操作完成后再试"),
    "AUTH_SESSION_CHANGED": (4, "本地登录状态已变化", "重新查询当前状态"),
    "AUTH_QR_NOT_PENDING": (4, "当前没有待扫码的二维码", "运行 qqm auth qr-start 生成二维码"),
    "AUTH_REQUEST_FAILED": (4, "QQ 音乐登录操作未完成", "在官方客户端确认账号状态后再试"),
    "AUTH_PROFILE_UNAVAILABLE": (4, "登录凭据缺少读取收藏所需的账号标记", "运行 qqm auth refresh 或由本人重新扫码"),
    "AUTH_REFRESH_FAILED": (4, "QQ 音乐拒绝刷新登录状态", "运行 qqm auth qr-start 重新扫码"),
    "MANIFEST_INVALID": (7, "无法读取本地配乐清单 JSON", "检查清单路径及 JSON 数组结构"),
    "OUTPUT_EXISTS": (7, "二维码输出文件已存在", "选择一个新的 PNG 路径"),
    "OUTPUT_WRITE_FAILED": (7, "未能写入请求的输出文件", "检查文件夹权限及输出路径"),
    "RATE_LIMITED": (5, "曲库查询暂时限流", "等待 retry_after_seconds，再发起新的只读查询"),
    "NETWORK_UNAVAILABLE": (6, "无法连接曲库", "检查网络后重试，桌面播放控制可独立使用"),
    "UPSTREAM_TIMEOUT": (6, "曲库查询超时", "稍后重试或打开官方网页"),
    "UPSTREAM_ERROR": (6, "曲库请求未成功", "稍后重试或使用官方网页"),
    "UPSTREAM_SCHEMA_CHANGED": (6, "曲库返回结构与当前版本不符", "运行 qqm doctor 确认依赖版本并复核适配器"),
    "CATALOG_UNAVAILABLE": (6, "曲库依赖不可用", "用当前 Python 环境安装项目依赖"),
    "CACHE_UNAVAILABLE": (7, "本地缓存或限流库不可用", "检查缓存目录权限与 SQLite 状态，或设置 QQM_CACHE_DIR"),
    "SMTC_UNAVAILABLE": (8, "Windows 媒体会话接口不可用", "运行 qqm doctor 检查 WinRT 与交互式 Windows 会话"),
    "PLAYER_NOT_INSTALLED": (8, "未找到 QQMusic.exe", "安装官方桌面端或设置 QQM_PLAYER_EXE 为其完整路径"),
    "PLAYER_NOT_RUNNING": (8, "未检测到 QQ 音乐进程和媒体会话", "手动启动 QQ 音乐并选曲，或明确调用 player launch"),
    "PLAYER_NO_SESSION": (8, "Windows 未提供可识别的 QQ 音乐媒体会话", "先在桌面端加载一首歌，确认系统媒体面板出现 QQ 音乐"),
    "PLAYER_AMBIGUOUS": (8, "检测到多个 QQ 音乐媒体会话", "关闭多余会话后重试"),
    "PLAYER_CONTROL_UNAVAILABLE": (8, "该媒体会话未开放这一项控制", "在官方客户端执行该操作"),
    "PLAYER_CONTROL_REJECTED": (8, "媒体会话未接受操作", "在官方客户端确认状态"),
    "PLAYER_ACCESS_DENIED": (8, "Windows 拒绝访问媒体会话", "在运行 QQ 音乐的交互式账户下执行"),
    "PLAYER_TIMEOUT": (8, "Windows 媒体会话操作超时", "先查看桌面端状态再决定是否重试"),
    "DESKTOP_UNAVAILABLE": (8, "QQ 音乐桌面播放接口不可用", "核对桌面适配器、Windows 图形会话和 QQ 音乐客户端"),
    "DESKTOP_TARGET_NOT_FOUND": (8, "无法在 QQ 音乐桌面端找到指定曲目或歌单", "在客户端核对目标及当前可用的歌单"),
    "DESKTOP_TARGET_AMBIGUOUS": (8, "QQ 音乐桌面端显示多个可能匹配的目标", "指定准确歌曲 MID 或歌单 ID，并在客户端核对版本"),
    "DESKTOP_PLAYBACK_UNCONFIRMED": (8, "无法确认 QQ 音乐桌面端已播放指定目标", "先查看桌面端当前曲目和队列，再决定后续操作"),
    "DESKTOP_BUSY": (8, "QQ 音乐桌面端正在处理另一个播放操作", "查看客户端当前状态，待操作结束后再决定是否播放"),
    "LAUNCH_FAILED": (8, "QQ 音乐启动请求失败", "检查客户端路径，或从开始菜单启动"),
    "OPEN_LINK_FAILED": (8, "系统未能打开官方歌曲链接", "将返回的 URL 粘贴到浏览器"),
    "ENGINE_NOT_FOUND": (2, "未找到指定的音乐引擎", "运行 qqm engine list 查看可用引擎"),
    "ENGINE_CONFLICT": (2, "曲目引用所属引擎与 --engine 参数冲突", "保持曲目引用与 --engine 一致，或省略其中一个"),
    "ENGINE_UNSUPPORTED": (3, "当前音乐引擎不支持这项能力", "运行 qqm engine status 查看当前引擎的能力声明"),
    "ENGINE_UNAVAILABLE": (8, "当前音乐引擎暂不可用", "运行 qqm engine status 检查连接与运行状态"),
    "ENGINE_DEMO_BLOCKED": (8, "当前处于离线演示模式，已拦截真实播放或外部请求", "先退出演示模式或显式切换回真实引擎"),
    "CANCELLED": (130, "操作已取消", "如有需要重新运行命令"),
    "INTERNAL_ERROR": (1, "CLI 遇到未预期的错误", "运行 qqm doctor 并记录命令和 error.details.type"),
}


class CliError(Exception):
    def __init__(self, code: str, *, message: str | None = None, hint: str | None = None, **details):
        self.code = code
        self.exit_code, default_message, default_hint = ERRORS[code]
        self.message = default_message if message is None else message
        self.hint = default_hint if hint is None else hint
        self.details = details
        super().__init__(self.message)

    def as_json(self) -> dict:
        error = {"code": self.code, "message": self.message, "hint": self.hint}
        if self.details:
            error["details"] = self.details
        return {"ok": False, "error": error}
