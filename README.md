おゆみだよ～（挨拶）もし何かの手助けになりましたら幸い！

# アスガルド出力ツール

AsgardのDAT素材をプレビュー・書き出しする非公式のWindows向けツールです。

## 版の選び方

- [リマスターあり版](remaster/README.md) は HQx に対応しています。HQx と MP4 には外部FFmpegが必要です。
- [リマスターなし版](no-remaster/README.md) は nearest で拡大します。MP4 には外部FFmpegが必要です。

Windowsでのビルド方法は各版の BUILD_JA.md を参照してください。
ゲームのDAT・画像・音声・DBは含めていません。素材は利用条件を確認して用意してください。

## エフェクト参照情報

ゲーム由来の参照インデックスは含めていません。DATから直接解析できる定義は表示できます。
参照情報が必要な複雑な定義は、対応するローカルの effect_reference_index.json が無い場合、
プレビューできません。配置方法は各版の BUILD_JA.md を参照してください。

## 更新履歴

公開版の変更は [CHANGELOG.md](CHANGELOG.md) に記録します。
