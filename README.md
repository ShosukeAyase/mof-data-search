# 財務省データ検索（*.mof.go.jp 系列推移＋文書検索）

財務省公式サイト（*.mof.go.jp）のPDF・スプレッドシート・HTMLから抽出した
財政系列データ（309,386点・294系列、1868年度〜）の推移グラフと、
文書カタログ45,992件の検索を、サーバー不要の静的サイトとして公開する
リポジトリです。UIは15言語対応（日本語・English・中文・Español・
Русский・Français・Deutsch・Italiano・Bahasa Indonesia・العربية・
Português・हिन्दी・한국어・ไทย・עברית）。

- データ基準日: 2026-12-27
- 出典：財務省（www.mof.go.jp 等、*.mof.go.jp）
- ライセンス: 財務省ウェブサイトのコンテンツは、特段の注記がない限り
  公共データ利用規約（第1.0版）PDL1.0 の下で利用できます。
  利用時は出典表示（「出典：財務省」）を行ってください。
  https://www.digital.go.jp/resources/open_data/public_data_license_v1.0
- 外部参照データ（名目・実質GDP、東京最低賃金、厚労省の所定内給与
  中位数）はPDL1.0の対象外で、出典は内閣府・厚生労働省
  （`reference_data.json` 内にURL・定義を明記）。

## 構成

- `docs/` — 生成済み静的サイト（GitHub Pages の公開元）。
  - `docs/index.html` — 本体（UI・15言語辞書・ラベル用語集・マニフェスト）。
  - `docs/data/series_<大分類番号>_<連番>.json.gz.b64` — 系列データの
    大分類別gzip圧縮JSONシャード（base64テキスト化。GitHubコネクタの
    スナップショットpushがUTF-8テキストのみ受付のため。展開後各約20MB
    以下、大分類選択時にfetch→atob→DecompressionStreamで展開して
    遅延読み込み）。
    一覧は `docs/data/manifest.json`。
  - `docs/catalog.json.gz.b64` — 文書カタログのgzip圧縮JSON（base64テキスト化）
    （検索タブ初回表示時に読み込み）。
  - `docs/search/` — 全文検索インデックス置き場。コーパスDBのあるPCで
    OCR完了後に `build_search_index.py` が生成する分割インデックスを
    配置します。未配置の間、検索はカタログ一致のみです。
- `build_static_site.py` — サイト生成器（標準ライブラリのみ）。
- `extract_merged.tsv.gz.b64` — 系列データの原表（生成器の入力、約89MBを
  gzip圧縮＋base64テキスト化して約5.3MBで収録。平文 `extract_merged.tsv` は
  .gitignore 対象のローカル作業コピーで、リポジトリには入れません。
  系列データを更新したらPC側で再圧縮してこのファイルをコミット
  してください。日次同期のActionsはこれを展開してサイトを
  再生成します）。
- `category_map.tsv` / `i18n.json` / `label_glossary.json` /
  `reference_data.json` — 分類表・UI辞書・ラベル用語集・外部参照データ。
- `mof_pdf_metadata.tsv` / `mof_sheet_metadata.tsv` — 文書カタログ原表。
- `sync/` — 日次同期（財務省サイトの新着RSS＋セクション索引差分）。
  詳細は `sync/README.md`。`.github/workflows/sync.yml` が毎日実行し、
  カタログ更新とサイト再生成をコミットします。

データはgzip圧縮＋base64テキスト化済みで、全ファイルがUTF-8テキストです。
リポジトリ全体は約29MB、最大ファイルは `mof_pdf_metadata.tsv`
（約9.7MB）です。閲覧にはgzip展開
（DecompressionStream）対応の現行ブラウザが必要です。

## 公開（GitHub Pages）

```sh
git init
git add .
git commit -m "Initial commit: MOF data search static site"
gh repo create <repo-name> --public --source=. --push
```

その後、リポジトリの Settings → Pages で Source を
「Deploy from a branch」、Branch を `main` / `/docs` に設定すると
`https://<user>.github.io/<repo>/` で公開されます。

## ローカル確認

データシャードを fetch で読むため file:// では動作しません。

```sh
cd docs && python -m http.server
# http://127.0.0.1:8000/ を開く
```

## 再生成・更新

```sh
base64 -d extract_merged.tsv.gz.b64 | gunzip > extract_merged.tsv  # 平文が無い場合のみ
python build_static_site.py --out docs
```

日次同期は GitHub Actions（`.github/workflows/sync.yml`、毎日21:17 JST）
が自動実行します。系列データの再抽出はコーパスのあるPC側で行い、
`gzip -9 extract_merged.tsv` してから `base64` でテキスト化し、
`extract_merged.tsv.gz.b64` をコミットしてください。

## データの由来と限界

- 系列データは財務省資料から自動抽出し、会計恒等式・系列間照合・
  前年列照合・公表総額照合等の複数経路で検証したものです。
  抽出誤りの可能性は残るため、各数値に出典文書へのリンクを
  付けています。重要な判断では原典を確認してください。
- 区分（当初・補正後・変更後・実績など）が異なる値は別系列です。
  欠測年度はグラフで線を繋がず、ゼロ埋めもしていません。
- カタログは *.mof.go.jp のリンク巡回とアーカイブ索引から収集した
  生存文書の一覧です。リンクされていない文書は含まれません。
