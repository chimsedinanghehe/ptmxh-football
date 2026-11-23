# Cache cho preprocess và spaCy

## Quyết định phạm vi

Hiện tại chưa cần một kiến trúc incremental cho toàn pipeline. Không tạo processing
manifest, dependency index, artifact theo từng stage, snapshot publisher, rollback hay
garbage collection.

Phạm vi chỉ gồm hai phép tính tốn nhiều thời gian và có thể cache an toàn theo page:

- Tránh parse lại HTML của những trang Wikipedia không thay đổi.
- Tránh chạy lại spaCy cho paragraph của page/revision đã được phân tích.

## Snapshot nào đã có?

Pipeline đã có hai file lưu trạng thái cần thiết:

- `data/raw/wikipedia/checkpoint.json` liệt kê các raw page đang thuộc snapshot crawl.
- `data/interim/pages.jsonl` là snapshot kết quả preprocess mà các bước downstream đang đọc.

Trước thay đổi này, `preprocess_raw()` chỉ dùng checkpoint để chọn raw file. Hàm luôn tạo
danh sách rỗng, đọc toàn bộ raw page, gọi `preprocess_page()` cho từng page rồi ghi đè
`pages.jsonl`. Nó không hề đọc snapshot preprocess cũ, nên có snapshot vẫn xử lý lại.

## Cách cache tối giản

`pages.jsonl` vừa là output đầy đủ, vừa là cache cho lần chạy kế tiếp:

1. Đọc `pages.jsonl` hiện tại và index record theo `(page_id, revision_id)`.
2. Đọc danh sách raw file active từ checkpoint như trước.
3. Nếu cặp `(page_id, revision_id)` đã có và đúng `PREPROCESS_VERSION`, dùng lại record.
4. Nếu page mới, revision đổi hoặc version parser đổi, gọi `preprocess_page()`.
5. Ghi lại một `pages.jsonl` đầy đủ theo snapshot raw active.

Mỗi record được ghi `_preprocess_version`. Khi logic parser thay đổi theo cách làm output
cũ không còn hợp lệ, chỉ cần tăng hằng `PREPROCESS_VERSION` trong
`preprocessing/pipeline.py`; toàn bộ record cũ sẽ miss một lần rồi trở thành cache mới.

Record cũ chưa có `_preprocess_version` được xem là version 1 để tận dụng snapshot hiện
có khi chuyển đổi lần đầu.

## Những gì không thay đổi

- Raw JSON vẫn là nguồn dữ liệu gốc.
- Checkpoint crawl vẫn quyết định page nào đang active.
- Downstream vẫn đọc một file `data/interim/pages.jsonl` đầy đủ.
- Structured extraction, text extraction, inference, validation và Neo4j chưa incremental.
- Xóa `pages.jsonl` vẫn là cách yêu cầu full preprocess rebuild.

## Hành vi cần kiểm thử

- Lần đầu: tất cả page là cache miss.
- Chạy lại cùng page/revision: tất cả page là cache hit và không gọi parser.
- Revision đổi: chỉ page đó được preprocess lại.
- Page bị bỏ khỏi checkpoint: record đó không còn trong snapshot output mới.
- Tăng `PREPROCESS_VERSION`: các record version cũ được preprocess lại.

Summary của lệnh preprocess ghi `cache_hits` và `cache_misses` để có thể kiểm tra trực
tiếp cache có hoạt động hay không.

## Cache spaCy theo page

Lệnh `extract text` vẫn đọc toàn bộ snapshot `pages.jsonl`, nhưng không còn đưa tất cả
paragraph qua spaCy mỗi lần. Mỗi page có một DocBin tại:

```text
data/interim/spacy/<page_id>/<revision_id>-pre<preprocess_version>-<nlp_version>.spacy
```

Cache key thay đổi khi revision, preprocess version, model spaCy hoặc cache/tokenizer
version thay đổi. File DocBin giữ token, sentence boundary, lemma, POS và dependency parse
cho tất cả paragraph của page theo đúng thứ tự trong `pages.jsonl`.

Khi chạy `extract text`:

1. Page cache hit: đọc DocBin, không gọi spaCy cho paragraph của page đó.
2. Page cache miss: gom paragraph cùng các page miss khác vào một `nlp.pipe()` theo batch,
   sau đó ghi một DocBin cho từng page.
3. Luôn chạy lại linker và matcher trên các Doc đã tải hoặc vừa parse.

Việc luôn chạy linker và matcher là có chủ ý: đổi `nodes.parquet`, alias hoặc rule YAML
phải có hiệu lực ngay, nhưng không yêu cầu chạy lại phần phân tích ngôn ngữ của spaCy.

Lệnh in số `spaCy cache hits` và `misses` theo page. Có thể xóa
`data/interim/spacy` để yêu cầu rebuild toàn bộ cache spaCy.
