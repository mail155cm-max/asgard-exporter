おゆみだよ～（挨拶）

アスガルド出力ツール

v18・リマスターあり版です。AsgardのDAT素材をプレビューしたり、Bifrostの定義を見ながら画像やアニメーションを書き出したりできる、非公式のWindows向けツールです。

はじめかた

1. ZIPを全部展開してね。
2. AsgardExporter フォルダの AsgardExporter.exe を起動します。
3. AsgardフォルダとBifrostフォルダ（またはBifrost ZIP）を選びます。
4. 「個別プレビュー」「スキル・スペル」「一括出力」から使いたいものを選んでください。

Pythonは別に入れなくて大丈夫です。AsgardExporterWorker.exe と _internal も必要なので、展開したフォルダは丸ごと置いておいてね。一括出力先の初期値はホームフォルダ内の AsgardExports です。

書き出しとFFmpeg

PNG・GIF・APNGの書き出しとWAV合成にFFmpegは不要です。HQxを使うときは、hqx フィルター対応のFFmpegを用意してね。使わないときは拡大方式を nearest にすると、そのまま出力できます。

MP4出力とMP4への音声収録には、別途用意したFFmpegが必要です。ffmpeg をPATHに設定してください。MP4には libx264 と AAC に対応したビルドを使ってね。FFmpegは同梱・自動取得しません。

装備名とプレビュー

人体・Headは装備名、キー、DAT名から検索できます。装備名はItemDBとDAT名からの候補なので、ゲーム内での対応はまだ未確定です。

クリスタルストームの透明処理は仮補正です。音声の開始時刻やゲーム内の描画順・位置も、引き続き実機で確認が必要です。

設定と困ったとき

設定は %LOCALAPPDATA%\AsgardExporter\settings.json に保存されます。設定を戻したいときは、アプリを終了してからこのファイルを削除してください。起動時のエラーは同じフォルダの application.log を見てね。

未署名のためSmartScreenが警告する場合があります。配布元とSHA256を確認し、信頼できる場合のみ「詳細情報」から「実行」を選んでください。組織の制限がある場合は管理者に確認してください。

配布情報

BUILD_INFO.json に版・ビルド日時（UTC）・ソースコミットを記録しています。ZIPの照合には別添の SHA256SUMS.txt を使ってください。第三者ライセンスは ThirdPartyNotices にあります。

ゲームのDAT・画像・音声・DBは同梱していません。利用する素材の権利と利用条件は各自で確認してください。

更新履歴

公開版の更新は CHANGELOG.md に記録します。
