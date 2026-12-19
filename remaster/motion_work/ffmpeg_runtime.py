"""Optional user-installed FFmpeg for MP4 only. Never downloaded or bundled."""
import shutil


def require_ffmpeg():
    executable = shutil.which("ffmpeg")
    if not executable:
        raise ValueError("MP4出力には別途FFmpegが必要です。PATHにffmpegを設定するか、PNG・GIF・APNGを選んでください。")
    return executable
