"""VideoScribe · 本地视频文稿采集器。"""

# 诊断与子进程报错共用显示名，避免暴露异常中的本地路径。
PACKAGES = {
    "requests": "requests", "yt_dlp": "yt-dlp", "yt_dlp_ejs": "yt-dlp-ejs",
    "numpy": "NumPy", "imageio_ffmpeg": "imageio-ffmpeg", "sherpa_onnx": "sherpa-onnx",
}
