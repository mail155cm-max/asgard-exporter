# アスガルド出力ツール v18 リマスターあり版のビルド

Windows x64 と Python 3.12 を用意し、PowerShell で `./build_windows.ps1` を実行します。
依存パッケージ取得にネット接続が必要です。テスト、PyInstallerビルド、
Workerの自己検査を実行し、release/ にZIPと SHA256SUMS.txt を生成します。
GitHub Actions では専用ブランチへの push でもビルドします。

BUILD_INFO.json はビルド時に生成します。GitHub Actions では GITHUB_SHA、
ローカルでは Git の HEAD と変更有無を記録します。Git情報がない場合は unknown です。
未コミットの変更があるローカルビルドは配布元コミットだけでは再現できません。

FFmpegは同梱しません。MP4 とHQxには PATH 上の外部FFmpegが必要です。
Windows実画面とゲーム内挙動は別途確認してください。

## エフェクト参照データ

ゲーム由来の参照インデックスは同梱していません。単純な定義はDATから直接読み取ります。
複雑な定義で参照情報が必要な場合は、権利と利用条件を確認したうえで、手元の
`motion_work/effect_reference_index.json` を配置してビルドしてください。
配布する場合は、そのデータがZIPに含まれることにも注意してください。
