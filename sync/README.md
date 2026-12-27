# 財務省検索プラットフォーム 日次同期（Lane C）

## 同期頻度について（重要）

**同期は1日1回です。** ユーザーが2026-12-26に「5－15分毎ではなく1日ごと」と
訂正したためで、後日の「リアルタイム同期」という言い方もこの日次機構を指します。
5〜15分ポーリングは実装していません。検知遅延は最大で約1日です。
週1回、全カタログURLへのHEAD照合（置換・削除検知）を追加で回します。

## 何をするか

`sync_daily.py`（標準ライブラリのみ、pip不要）が1回分を実行します。

1. **新着情報RSS** `https://www.mof.go.jp/news.rss` を取得（2026-12-27実測確認：
   HTTP 200、`application/rss+xml`、完全な`<item>`が70〜81件。財務省サーバーは
   転送を途中で切るため、末尾の不完全itemは捨てて再試行し最長本文を採用します。
   新着は先頭側なので日次検知には影響しません）。未処理itemのリンク先ページを開き、
   PDF／スプレッドシートへのリンクを抽出します。
2. **セクション索引ページ**（下表12ページ）から同様にリンクを抽出します。
   RSSに載らない静かな追加・差し替えの検知用です。
3. `mof_pdf_metadata.tsv`（39,809行）／`mof_sheet_metadata.tsv`（6,183行）と差分を取ります。
4. 新規リンクと、再び現れた既知リンクを **HEADで検証**します（本文はダウンロード
   しません）。変更検知は Last-Modified（カタログ値と比較）と Content-Length
   （状態ファイルに記録した前回サイズと比較。カタログTSVにサイズ列が無いため）。
5. HEAD 200 の新規行だけを既存形式（PDF 6列／シート 7列、タイトル・参照元・
   Last-Modified付き）でカタログ末尾に追記し、変更行は Last-Modified をその場で
   更新します。404/410（dead）は報告のみで**行は削除しません**（履歴保持）。
   結果は JSON＋テキスト要約（new / changed / dead / unchanged / unverified）で出ます。

`--weekly` では今日見たリンクではなく全カタログURL（約46,000件）をHEADします。
結果はチェックポイントJSONLに逐次保存され、`--resume` で途中から再開できます。

### セクション索引ページ（2026-12-27実測の文書リンク数）

セクションのトップページだけでは文書リンクがほぼ無い（実測0〜3件）ため、
各セクションに「トップ＋文書密度が高く年度でURLが変わらない索引」を置いています。
後者は既存カタログの参照元カウントを根拠に選びました。

| セクション | ページ | 文書リンク実測 |
|---|---|---|
| 予算 | `policy/budget/index.html` | 2 |
| 予算・歳入歳出報告 | `policy/budget/report/revenue_and_expenditure/` | 37 |
| 国債 | `jgbs/index.html` | 0 |
| 国債・告示 | `jgbs/reference/kokuji_jgbs/index.htm` | 511 |
| 税制 | `tax_policy/index.html` | 0 |
| 税制・租税及印紙収入 | `tax_policy/reference/taxes_and_stamp_revenues/data.htm` | 52 |
| 財政統計 | `policy/budget/reference/statistics/data.htm` | 36 |
| 理財局国有財産 | `policy/national_property/index.html` | 1 |
| 国有財産・報告 | `policy/national_property/publication/report/index.htm` | 10 |
| 対外資産関係 | `policy/international_policy/index.html` | 3 |
| 対外・国際収支 | `policy/international_policy/reference/balance_of_payments/notice/index.htm` | 24 |
| 対外資産残高IIP | `english/policy/international_policy/reference/iip/index.htm` | 29 |

（全て `https://www.mof.go.jp/` 配下。転送切断の影響で件数は実行ごとに多少揺れます。）

## 礼儀・安全側の仕様

- 取得するのはRSSとHTML索引／itemページの本文だけ。PDF・シート本文は取得しません。
- ホスト別レート制限：日次 2 req/s、週次 5 req/s、上限10 req/s（`--rate`で変更可、上限は超えられません）。
- HTTP 429（または Retry-After 付き403）で即停止し、その回はカタログに何も書きません（終了コード3）。
- `--dry-run` は何も書きません（カタログ・状態・レポートファイル全て無し、要約は標準出力のみ）。
- 状態は `sync_state.json`（処理済みRSSリンク、HEADサイズ、最終実行時刻）。
  RSS itemはページ取得に成功して初めて「処理済み」になります。

## GitHub Actions セットアップ

想定リポジトリ構成（`files/` の中身をリポジトリ直下に置く形）：

```
mof_pdf_metadata.tsv  mof_sheet_metadata.tsv   # カタログ
extract_merged.tsv.gz.b64  build_static_site.py  # 系列入力はgzip+base64テキストで収録
# 平文 extract_merged.tsv は .gitignore 対象。Actionsが展開して使う
docs/                                          # 生成物（Pages公開元）
sync/sync_daily.py  sync/README.md  sync/test_sync_daily.py
.github/workflows/sync.yml                     # ← sync/.github/workflows/sync.yml をここへコピー
```

1. 上記構成でリポジトリを作り、`sync/.github/workflows/sync.yml` を
   リポジトリ直下の `.github/workflows/sync.yml` にコピーしてpushします。
2. Actions の権限で workflow に contents write を許可します
   （Settings → Actions → General → Workflow permissions: Read and write）。
   ワークフロー側でも `permissions: contents: write` を宣言済みです。
3. スケジュール：毎日 21:17 JST に日次同期、土曜 22:47 JST に週次全件HEAD。
   手動実行（workflow_dispatch）では weekly / dry_run を選べます。
4. 変更があればカタログ・状態・静的サイトをコミットしてpushします。
   GitHub Pages を `static-site/`（または生成物を置いた場所）に向ければ公開できます。

アクションはバージョン固定済み：`actions/checkout@v4.2.2`、
`actions/setup-python@v5.3.0`、Python 3.12、pip依存は通常不要です。

## Actionsで回るもの／PCが要るもの

| 処理 | Actions | 理由 |
|---|---|---|
| `sync/sync_daily.py`（日次・週次） | ✅ | 標準ライブラリのみ、本文DLなし |
| `build_static_site.py` | ✅ | 標準ライブラリのみ、TSV入力 |
| `extract_property_geppo.py` | △ | ファイル入出力のみ（openpyxl/xlrd）。ただし入力シートがリポジトリの `geppo/` にある場合だけ。新規シートのダウンロードはしません |
| `extract_ministry.py` / `extract_property.py` / `extract_requests.py` | ❌ PC | `--root` でミラー指定は可能だが、入力が `D:\mof-pdf` の全PDFミラー（約27GB）でリポジトリに無い |
| `extract_trial.py` / `extract_trial2.py` | ❌ PC | `D:\mof-corpus\corpus.sqlite` と `D:\mof-pdf` がハードコード |
| `extract_history.py` | ❌ | `/tmp/audit/...` ハードコードで現状どこでもそのままは動かない |
| `ingest_sheets.py` / `build_corpus*.py` / `ocr_corpus.py` / `build_search_index.py` | ❌ PC | コーパスDB・OCR・全文索引はPC側の資産 |

つまり日次で自動更新されるのは**カタログと静的サイトのカタログ検索**までです。
新規PDFのダウンロード→テキスト抽出→全文索引→系列再抽出は、PCを起動したときに
差分だけ取り込む運用が残ります（同期レポートの new 一覧がその作業リストになります）。
系列TSVはPCで再生成し、gzip圧縮＋base64テキスト化して `extract_merged.tsv.gz.b64` としてコミットしてください（平文は約89MBのためリポジトリに入れません。圧縮データはすべてbase64テキスト形式です。日次同期は base64 -d | gunzip で展開してサイトを再生成するので、カタログ更新の反映は自動で回ります）。

## 失敗時の挙動

- **429/403+Retry-After**：即停止、書き込みなし、終了コード3。Actionsでは赤くなります。
  次回スケジュールで自然に再試行されます（RSS itemは未処理のまま残ります）。
- **個別ページの取得失敗**：`page_errors` に記録して続行。そのRSS itemは
  「処理済み」にしないので次回再試行されます。
- **HEADのネットワークエラー／200・404・410以外**：`unverified` として報告し、
  新規・変更・削除のどれにも数えません。カタログにも書きません。
- **転送切断**（財務省サーバーの既知挙動）：再試行して最長本文を採用し、
  `truncated_transfer: true` をレポートに残します。末尾付近のリンクを取りこぼす
  可能性は残りますが、翌日の再取得と週次HEADで補われます。
- **週次が途中で落ちた場合**：`weekly_checkpoint.jsonl` が残るので
  `--weekly --resume` で続きから。完走するとチェックポイントは消えます。
- **コミット競合**：`concurrency` で同時実行を直列化しています。手作業pushと
  ぶつかった場合はワークフローが失敗するので再実行してください。

## ローカル実行とテスト

```bash
cd files/sync
python3 sync_daily.py --dry-run            # 取得＋差分＋HEADのみ、書き込みなし
python3 sync_daily.py                      # 本実行（../ のカタログを更新）
python3 sync_daily.py --weekly --resume    # 週次全件HEAD（再開可）
python3 test_sync_daily.py                 # 合成フィクスチャ＋5万行ロードテスト（通信なし）
```

テスト内容：新規／変更（Last-Modified・サイズ両方）／dead（既知404・新規410）／
不変／未検証の分類、切断RSSの復旧、リンク抽出、カタログ追記形式（6列／7列・
relpath）、5万行カタログのロードと3万候補の差分（実測：ロード約0.5秒、差分約0.6秒）。

## 制限

- RSSは最新約70〜80件しか載らず、転送切断で末尾（古い側）が欠けます。
  数日止まるとRSSの窓から溢れた新着はセクション索引と週次HEADでしか拾えません。
- セクション索引は12ページ固定です。索引に載らない場所への静かな追加は
  週次HEADでも「既知URLの変更・削除」しか分からず、新規URLは検知できません
  （それには定期的な再クロール／棚卸しが別途必要です）。
- サイズ変更検知は、状態ファイルに前回サイズがあるURLだけです（初回HEADでは
  サイズを記録するだけ）。Last-Modifiedが無い／変わらない差し替えは
  サイズ記録が貯まるまで見逃し得ます。
- 変更された文書の旧版保持・系列の再抽出・要確認キューは本スクリプトの範囲外で、
  PC側パイプラインの仕事です（設計文書の取り込みパイプライン参照）。
