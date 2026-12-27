# search/ — 全文検索インデックス置き場

`build_search_index.py`（コーパスDBのあるPCでOCR完了後に実行）が生成する分割インデックス（manifest.json / terms-*.bin.gz.b64 / docs-*.json.gz.b64 等、圧縮データはbase64テキスト化して配置）をここに配置します。未配置の間、検索タブはカタログ一致のみで動作し、その旨を表示します。
