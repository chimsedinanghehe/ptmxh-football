# KẾ HOẠCH TRIỂN KHAI DỰ ÁN — FOOTBALL RELATION KNOWLEDGE GRAPH

> **Ghi chú triển khai 11/11/2026:** đặc tả gốc bên dưới giữ nguyên để truy vết baseline 10
> quan hệ. Bản chạy hiện tại mở rộng thêm `REPRESENTED_BY` và
> `LEFT_CLUB_DUE_TO_CONFLICT` theo yêu cầu đề tài; các mẫu mạnh được tự chấp nhận sau role,
> context, negation/hypothetical/rumour gates vì hiện chưa thể duyệt tay. Xem số liệu thật và
> giới hạn đánh giá trong `docs/planning/PROGRESS.md` và ontology hiện hành trong
> `docs/architecture/RELATION_ONTOLOGY.md`.
>
> **Cập nhật chính sách nguồn:** production chỉ sử dụng trang Wikipedia. Agent, môi giới
> chuyển nhượng, ảnh hưởng chiến thuật và mâu thuẫn phải có evidence từ Wikipedia; không
> duy trì hoặc yêu cầu danh sách bài báo chọn thủ công.

> **Tài liệu đặc tả cho Codex triển khai trực tiếp.** Ngôn ngữ tài liệu: tiếng Việt; tên class, bảng, cột, quan hệ và hàm sử dụng tiếng Anh.  
> **Đề tài số 7:** Xây dựng mạng lưới cầu thủ và huấn luyện viên bóng đá quốc tế bằng xử lý ngôn ngữ tự nhiên.  
> **Phiên bản kế hoạch:** 1.0 — 02/11/2026. **Hạn nộp giai đoạn 1:** trước 23:59 ngày 11/11/2026 (Asia/Bangkok).  
> **Ràng buộc bất biến: KHÔNG DÙNG LLM để trích xuất quan hệ.** Không tích hợp OpenAI, Gemini, Claude, Ollama, vLLM, API của mô hình sinh hay prompting. Được sử dụng spaCy NLP truyền thống (NER, POS, lemma, dependency parser), regex hỗ trợ làm sạch, matcher và các quy tắc thủ công.

---

## 0. CHỈ DẪN CHO CODEX — ĐỌC TRƯỚC KHI VIẾT CODE

Bạn là kỹ sư triển khai toàn bộ repository. Thực hiện từng giai đoạn trong phần 15, ưu tiên **pipeline chạy được từ đầu đến cuối** và dữ liệu có khả năng kiểm chứng thay vì số lượng ảo.

**Nguyên tắc bắt buộc:**

1. Không dùng LLM dưới bất kỳ hình thức nào cho pipeline trích xuất/kiểm chứng. Không tự ý đổi sang LLM khi rule-based gặp khó khăn.
2. Không tạo nút, cạnh, số liệu hay bằng chứng giả để đạt KPI. Fixtures giả định chỉ đặt trong `tests/fixtures/` và tuyệt đối không nhập vào production graph.
3. Mỗi quan hệ trong graph phải có `evidence_refs`, nguồn, phương pháp suy ra, độ chính xác thời gian và trạng thái kiểm chứng. Quan hệ suy diễn (`TEAMMATE_OF`, `COACHED_PLAYER`) phải có các bản ghi thành viên/đội hình và quy tắc thời gian truy xuất được.
4. Cài đặt crawler có User-Agent mô tả ứng dụng và thông tin liên hệ cấu hình từ `.env`, timeout, retry có backoff, caching, checkpoint/resume; tôn trọng yêu cầu của Wikimedia và điều kiện sử dụng các website khác.
5. Các bước CLI phải chạy độc lập, idempotent và có thể tiếp tục sau lỗi. Không xoá dữ liệu gốc trong quá trình làm sạch.
6. Nếu không đủ dữ liệu/độ tin cậy để hỗ trợ một loại cạnh, ghi rõ thiếu hụt vào báo cáo; **không tạo cạnh bằng suy đoán**.
7. Viết tests trước hoặc song song cùng từng module. Chạy test trên fixture trước khi crawl diện rộng. Ghi log, số bản ghi được chấp nhận/từ chối, lý do từ chối.
8. Không được giả định Graph Data Science đã cài sẵn hoặc được cấp phép. Hỗ trợ fallback NetworkX cho thuật toán cơ bản; hướng dẫn kiểm tra GDS trước khi bật.
9. Dùng phiên bản thư viện tương thích được pin qua lockfile hoặc requirements với mức version ổn định, kiểm tra tài liệu hiện hành; không cố định bừa phiên bản Neo4j/GDS dễ xung đột.
10. Khi hoàn tất mỗi milestone, cập nhật checklist `docs/planning/PROGRESS.md`, số liệu thực tế trong `outputs/metrics/` và hướng dẫn chạy. Không khẳng định chức năng đã hoàn tất nếu chưa được chạy và kiểm tra.

### Định nghĩa hoàn thành chính

- Một lệnh hoặc chuỗi lệnh documented có thể chạy được: **seeds → crawl → normalize → NLP extraction → rule inference → validation → CSV/Parquet → Neo4j → statistics → report assets**.
- Có tối thiểu **10 nhãn quan hệ được định nghĩa, test và triển khai**; trong báo cáo phân biệt số loại đã triển khai và số loại thực sự có cạnh hợp lệ.
- KPI về quy mô là **mục tiêu**, không phải kết quả được bảo đảm: ít nhất **2.000 nút / 5.000 cạnh / 10 loại quan hệ có dữ liệu** nếu nguồn cho phép; khi giảng viên xác nhận phạm vi quốc tế thu hẹp thì mục tiêu dự phòng ≥1.000 nút, vẫn theo dõi yêu cầu 5.000 cạnh cho đến khi được xác nhận khác. Đề gốc ghi “2000 nghìn nút” có tính mơ hồ: phải xác nhận yêu cầu 2.000 hay 2.000.000; không âm thầm diễn giải thành kết quả.
- Chất lượng mục tiêu ≥90% precision trên tập cạnh được kiểm tra thủ công **ở giai đoạn cuối kỳ**; giai đoạn nộp 11/11 cần có phương pháp đánh giá và mẫu kiểm tra sơ bộ.
- Repository có README, file cấu hình mẫu, kiểm thử, báo cáo thống kê, schema, thiết kế quan hệ, link nguồn và script chạy thuật toán đồ thị.

---

## 1. MỤC TIÊU, PHẠM VI VÀ RANH GIỚI

### 1.1 Câu hỏi nghiên cứu

- Cầu thủ và HLV liên hệ với nhau qua câu lạc bộ, đội hình, huấn luyện, chuyển nhượng và quan hệ nghề nghiệp như thế nào?
- Những nhân vật nào có mức độ kết nối lớn hoặc là cầu nối giữa các cộng đồng bóng đá?
- Những cộng đồng liên quan đến CLB/giai đoạn/HLV nào được hình thành từ quan hệ có xác thực?
- Quan hệ trợ lý, ảnh hưởng chiến thuật, đại diện chuyển nhượng và mâu thuẫn được mô tả trong văn bản ra sao; NLP theo luật có thể nhận diện với precision như thế nào?
- Cuối kỳ: liệu các thuật toán mạng có thể gợi ý những cặp người **nên điều tra thêm** chứ không khẳng định quan hệ đã tồn tại?

### 1.2 Phạm vi chính

- Premier League, **mười mùa 2015/16–2024/25**. Mùa giải được coi là đối tượng thời gian, không phải nút bắt buộc của graph phân tích xã hội.
- Bao gồm những người từng tham gia đội một CLB Premier League trong kỳ nghiên cứu, các HLV trưởng liên quan, một phần trợ lý HLV, người đại diện có bằng chứng và các CLB nguồn/đích chuyển nhượng bên ngoài giải.
- Trọng tâm văn bản: Wikipedia **tiếng Anh**. Wikipedia tiếng Việt làm nguồn bổ sung khi hữu ích. Bài báo tiếng Anh/Việt sử dụng để xác minh quan hệ khó.
- **Wikidata chỉ là nguồn phụ** để tìm ID, alias, liên kết định danh và kiểm tra chéo; một statement Wikidata đơn lẻ không thay thế evidence văn bản/Infobox từ nguồn cho phép nếu tiêu chí giảng viên yêu cầu Wikipedia/bài báo.
- Bản giai đoạn 1: không cần thu thập tất cả các CLB thế giới hoặc tất cả mùa giải; ưu tiên chất lượng thực thể và bằng chứng.

### 1.3 Ngoài phạm vi

- Không trích xuất mọi tin đồn chuyển nhượng, mọi trận đấu, tỷ số hay mạng người theo dõi trên mạng xã hội.
- Không coi việc cùng được đề cập trong một trang là một quan hệ.
- Không coi cùng CLB nhưng khác năm là đồng đội hoặc HLV–cầu thủ.
- Không coi “worked with” đồng nghĩa với “assistant to”, và không coi “assistant to” tự động chứng minh ảnh hưởng chiến thuật.
- Không phân loại quan hệ chỉ bằng sentiment hoặc từ khóa đơn lẻ. Không sử dụng LLM.

### 1.4 Mục tiêu và thước đo

| Chỉ tiêu | Mục tiêu | Cách đo |
|---|---:|---|
| `total_nodes` | ≥2.000 | `MATCH (n:Entity) RETURN count(n)`; không gồm provenance nodes vì production provenance lưu dạng thuộc tính/bảng riêng |
| `total_edges` | ≥5.000 | `MATCH ()-[r]->() RETURN count(r)`; không đếm graph projection hoặc edge suy diễn trùng |
| `populated_relation_types` | ≥10 | `MATCH ()-[r]->() RETURN type(r), count(*)` và chỉ đếm type có ≥1 cạnh hợp lệ |
| `isolated_node_rate` | giảm tối đa; đo và báo cáo | Tỷ lệ nút bậc 0 trong mạng chính |
| `evidence_coverage` | 100% | Cạnh có nguồn trực tiếp hoặc `derived_from` hợp lệ |
| `sampled_precision` | hướng tới ≥0,90 | Kiểm tra thủ công phân tầng theo loại cạnh; không tự tuyên bố đạt khi chưa kiểm tra |
| `pipeline_reproducibility` | đạt | Chạy từ fixture offline và từ danh sách seed rõ ràng |

**Không tối ưu số cạnh bằng cách tạo clique đồng đội không kiểm chứng.** Báo cáo riêng số `candidate_edges`, `accepted_edges`, `rejected_edges`, số quan hệ duy nhất và tỷ trọng từng loại.

---

## 2. MÔ HÌNH DỮ LIỆU / ONTOLOGY

### 2.1 Loại nút chính

Sử dụng một nhãn cơ sở `:Entity` và các nhãn chuyên biệt:

- `:Person:Entity` — thực thể con người, có thuộc tính `roles` chứa `player`, `coach`, `agent` (một người có thể vừa là cầu thủ vừa là HLV; tránh tạo hai nút cho cùng người).
- Có thể gán thêm `:Player`, `:Coach`, `:Agent` cho cùng một `Person` khi đã xác thực vai trò, phục vụ query nhanh.
- `:Club:Entity` — CLB hoặc đội bóng; phân biệt đội một, U21, đội trẻ bằng `team_level` hoặc thực thể riêng khi dữ liệu yêu cầu.

Không đưa các nút `Season`, `Source`, `Event` vào đồ thị phân tích chính ở phiên bản 1 để tránh làm tăng số lượng nút chỉ nhằm đạt chỉ tiêu. Lưu season/source/event dưới thuộc tính quan hệ và bảng provenance bên ngoài. Có thể nâng cấp event graph riêng sau.

**Các thuộc tính tối thiểu cho `Entity`:**

```json
{
  "entity_id": "wd:Q12345",
  "entity_type": "Person",
  "name": "Example Person",
  "canonical_title": "Example Person",
  "wikidata_id": "Q12345",
  "wikipedia_url": "https://en.wikipedia.org/wiki/Example_Person",
  "aliases": ["Alternative name"],
  "roles": ["player", "coach"],
  "first_seen_source": "https://en.wikipedia.org/...",
  "country": null,
  "verification_status": "verified"
}
```

`entity_id` ưu tiên Wikidata QID; nếu chưa có, dùng `enwiki:<pageid>`; chưa xác định chắc chắn thì tạo `unresolved:<stable_hash>` và đưa vào danh sách review, không merge chỉ dựa tên. Tên của cùng người không phải khóa duy nhất.

### 2.2 Mười kiểu quan hệ bắt buộc

| # | Relationship type | Source → Target | Điều kiện chấp nhận | Nguồn/Phương pháp |
|---|---|---|---|---|
| 1 | `PLAYED_FOR` | Player → Club | Có bằng chứng cầu thủ thuộc đội một, có thời gian | Infobox career, Wikidata bổ trợ, bài viết |
| 2 | `MANAGED_CLUB` | Coach → Club | HLV trưởng/quyền HLV trưởng với nhiệm kỳ xác định | managerial Infobox, career section |
| 3 | `LOANED_TO` | Player → Club | Có ngữ nghĩa **cho mượn**, xác định đội đến; không đánh đồng với mua đứt | Infobox có `(loan)`, bài viết |
| 4 | `TRANSFERRED_TO` | Player → Club | Có sự kiện chuyển **chính thức**, không dùng tin đồn | career transfer text, tin tức xác nhận |
| 5 | `TEAMMATE_OF` | Player ↔ Player | Cùng thuộc **đội một** một CLB trong cùng mùa/giai đoạn xác thực | suy diễn từ roster/membership |
| 6 | `COACHED_PLAYER` | Coach → Player | HLV trưởng phụ trách CLB và cầu thủ thuộc đội một ở khoảng thời gian trùng thực tế | suy diễn có điều kiện thời gian |
| 7 | `ASSISTANT_TO` | Coach → Coach | Văn bản ghi rõ trợ lý của HLV nào, có entity arguments chuẩn | spaCy Matcher/DependencyMatcher |
| 8 | `TACTICALLY_INFLUENCED_BY` | Coach → Coach | Có phát biểu/bài báo khẳng định ảnh hưởng **về chiến thuật**, không suy ra từ trợ lý | NLP theo luật, kiểm chứng thủ công |
| 9 | `BROKERED_TRANSFER` | Agent → Player | Nêu rõ agent môi giới/đàm phán một thương vụ cụ thể của Player; cạnh lưu CLB đích và event date | NLP theo luật + 2nd source nếu có |
|10 | `CONFLICTED_WITH` | Player/Coach → Player/Coach | Mâu thuẫn nghề nghiệp được mô tả **rõ**, không dựa vào tranh luận trên mạng hay sentiment | NLP theo luật + kiểm chứng thủ công |

> Nếu một mối quan hệ khó quá ít dữ liệu: báo cáo thiếu hụt. Không hạ chuẩn ý nghĩa để có đủ 10 loại. Có thể triển khai thêm `REPRESENTED_BY` hoặc `PROMOTED_PLAYER` như **quan hệ bổ sung**, nhưng không đổi ý nghĩa của các nhãn trên.

#### Quy định riêng cho từng loại

- `TEAMMATE_OF` lưu cặp người theo **thứ tự ID chuẩn hóa** (min, max) để không có hai hướng trùng. Một cặp + CLB = một cạnh; thuộc tính `seasons` gom các mùa trùng nhau, `overlap_days`/`overlap_seasons` lưu thông tin đo được, có chứng cứ roster từng mùa. Không đếm mỗi câu nhắc đến là một cạnh.
- `COACHED_PLAYER`: nếu chỉ biết năm và chưa biết ngày, yêu cầu cùng mùa/roster có nguồn xác nhận; gán `temporal_granularity=season`, không nói đã trực tiếp ra sân dưới HLV nếu không có dữ liệu trận đấu.
- `PLAYED_FOR` thực chất là “thuộc đội một” / “đã chơi cho CLB” theo dữ liệu career, không được suy ra số trận hoặc số phút thi đấu nếu nguồn không có.
- `TRANSFERRED_TO`: trường `transfer_status=completed`; nguồn tin đồn (`rumoured`, `linked with`, `could sign`) phải reject.
- `LOANED_TO`: không có thông tin CLB gốc thì vẫn có thể lưu nếu việc cho mượn đến CLB đích là rõ, nhưng `from_club_id=null` và ghi thiếu dữ liệu.
- `ASSISTANT_TO`: xác định rõ Assistant và Manager, không đảo hướng trong câu bị động.
- `TACTICALLY_INFLUENCED_BY`: phải có tín hiệu rõ như `influenced by`, `modeled his tactics on`, `learned tactical ideas from`; không suy ra từ việc từng làm trợ lý.
- `BROKERED_TRANSFER`: chứng cứ phải là môi giới một thương vụ, không chỉ “là người đại diện” của cầu thủ.
- `CONFLICTED_WITH`: yêu cầu ngữ cảnh mang tính sự kiện được xác nhận; ghi `event_date`, `conflict_type` nếu có; không tự gán tốt/xấu hoặc kết luận bên nào đúng.

### 2.3 Thuộc tính cạnh tiêu chuẩn

```json
{
  "edge_id": "sha256(canonical_relation_key)",
  "source_id": "wd:Q111",
  "target_id": "wd:Q222",
  "relation_type": "ASSISTANT_TO",
  "context_club_id": "wd:Q333",
  "start_date": "2016-07-01",
  "end_date": "2019-06-30",
  "start_year": 2016,
  "end_year": 2019,
  "seasons": ["2016/17", "2017/18", "2018/19"],
  "temporal_granularity": "day",
  "method": "dependency_rule",
  "rule_ids": ["assistant_to_active_v1"],
  "confidence_tier": "reviewed",
  "verification_status": "reviewed",
  "evidence_refs": ["ev:example001"],
  "source_urls": ["https://en.wikipedia.org/wiki/..."],
  "created_at": "2026-11-02T00:00:00Z"
}
```

**Ví dụ JSON chỉ mô tả schema, không phải một quan hệ thực.** Không ghi chuỗi `sha256(...)` trực tiếp; tính hash thật từ key canonical. `confidence_tier` là nhãn theo luật (`structured_high`, `rule_high`, `needs_review`, `reviewed`) chứ không phải xác suất đã được hiệu chuẩn. `verification_status` ∈ `candidate`, `accepted`, `reviewed`, `rejected`.

Lưu evidence trong `data/processed/evidence.parquet` với: `evidence_id`, `source_url`, `page_id`, `revision_id`, `section`, `sentence`, `char_start`, `char_end`, `retrieved_at`, `source_type`, `source_license`, `extractor_version`. Chỉ giữ đoạn trích ngắn cần cho bằng chứng; tránh lưu/công khai toàn văn báo có bản quyền.

### 2.4 Quy tắc thời gian, khóa và trùng lặp

- Sử dụng khoảng thời gian nửa mở `[start, end)` nội bộ; ghi rõ precision `day`, `month`, `year`, `season`, `unknown`.
- Không chuyển một năm mơ hồ thành ngày 01/01 như thể ngày thật. Nếu cần khoảng ước lượng để kiểm tra, ghi `is_approximate=true` và không dùng cho suy luận nhạy cảm.
- `canonical_relation_key` = `(relation_type, canonical_source_id, canonical_target_id, context_id, event_key_or_interval)`; riêng `TEAMMATE_OF` gom theo `(source_id_sorted, target_id_sorted, club_id)`; riêng `COACHED_PLAYER` gom theo `(coach_id, player_id, club_id, managerial_spell_id)`.
- Hai nguồn nói về cùng một sự kiện hợp nhất bằng evidence list, không nhân đôi cạnh.
- Nhiều lần chuyển nhượng đến cùng CLB hoặc nhiều nhiệm kỳ HLV có thể tạo các cạnh riêng **nếu** khác sự kiện/nhiệm kỳ thực sự.
- Không cho phép self-loop cho 10 loại quan hệ này.

---

## 3. NGUỒN VÀ CHIẾN LƯỢC THU THẬP DỮ LIỆU

### 3.1 Thứ tự ưu tiên

1. **Wikipedia English**: danh sách mùa giải/CLB, hồ sơ Player, Coach, Agent, bảng Infobox, mục Career, Coaching career, Playing career, Personal life khi liên quan.
2. **Wikipedia Vietnamese**: nguồn phụ, không trộn tên người nếu chưa xác định cùng ID.
3. **Bài báo** (trang cho phép truy cập, theo điều kiện sử dụng): tài liệu chuyên môn chiến thuật, phỏng vấn, tin chuyển nhượng đã xác nhận, sự kiện mâu thuẫn.
4. **Wikidata**: tra QID, alias, liên kết và cross-check P54, P6087; không thay thế evidence chính ở bài nộp.

### 3.2 Khởi tạo danh sách seed

- Tạo `config/seeds.yaml`: 10 trang mùa giải Premier League 2015/16–2024/25, liên kết CLB tham dự, và danh sách các trang Wikipedia khởi tạo có thể kiểm chứng.
- Viết `seed_discovery.py`: đọc liên kết theo mục Teams / Clubs / Squads và lọc tên trang; log nguồn mỗi seed. Không giả định HTML/mục trang năm nào cũng giống nhau.
- Từ CLB và danh sách đội hình có nguồn, thu thập `roster_records` theo mùa, Player, Coach, và link đến Wikipedia biography.
- Crawl biography sau khi xác minh là Player/Coach liên quan phạm vi; có cơ chế lọc disambiguation pages, người cùng tên, người không chơi bóng đá.
- Với các quan hệ hiếm, mở rộng frontier từ liên kết có ngữ cảnh trong các trang Wikipedia đã crawl; **không lấy tin đồn chưa xác thực và không dùng bài báo ngoài Wikipedia**.

### 3.3 Client Wikimedia/API

- Ưu tiên MediaWiki Action API cho phần wikitext/HTML, IDs và revision; phân tích HTML có cấu trúc hoặc wikitext tùy ổn định của trang.
- Sử dụng `User-Agent` có tên dự án, phiên bản, liên hệ thật qua biến môi trường (`WIKI_USER_AGENT`).
- Yêu cầu tuần tự/hạn chế tốc độ; `timeout`, retry với exponential backoff và jitter; xử lý `429`, `503`, `maxlag`; cache dựa trên `page_id + revision_id`, tránh tải lại khi không đổi.
- Crawler phải chạy tăng dần, có `--limit`, `--resume`, `--force-refresh`, log lỗi có thể thử lại và checkpoint sau từng trang.
- Không crawl website không cho phép; không vượt paywall, anti-bot, robots hoặc giới hạn truy cập. Tin tức thu thập ít, tập trung nguồn có trích dẫn.

### 3.4 Format dữ liệu ở mỗi tầng

| Layer | Định dạng | Ví dụ nội dung |
|---|---|---|
| `raw` | JSON/HTML hoặc wikitext + metadata | page_id, rev_id, URL, sections, headers, fetched_at |
| `bronze` | Parquet/JSONL | bài viết đã trích thành section, đoạn và bảng Infobox |
| `silver` | Parquet | normalized entity, club spells, managerial spells, season rosters, sentence tokens |
| `candidates` | Parquet | relation candidate, rule_id, arguments, evidence, rejection reason |
| `gold` | CSV/Parquet | nodes, accepted edges, evidence table |
| `graph` | Neo4j | nhập idempotent theo `entity_id` và `edge_id` |

Tách `data/raw`, `data/interim`, `data/processed`, `outputs`, không commit dữ liệu đồ sộ hoặc nội dung báo có bản quyền vào git. Có metadata thống kê và sample an toàn trong repository.

---

## 4. PIPELINE NLP KHÔNG LLM

### 4.1 Thư viện

- `spaCy` với `en_core_web_sm` để chạy thử nhanh và tái lập; nếu cần benchmark thêm model spaCy khác thì phải ghi phiên bản, không sử dụng mô hình sinh.
- `spacy.matcher.Matcher`, `PhraseMatcher`, `DependencyMatcher`; `EntityRuler` cho từ điển tên CLB/alias; spaCy `Doc.ents`, token POS/LEMMA/DEP.
- `mwparserfromhell` hoặc BeautifulSoup để xử lý Wikipedia tùy raw format; `pandas`, `pyarrow`, `pydantic` kiểm định schema.
- Regex được phép cho **làm sạch**, nhận diện ngày/season/loan mark và một số mẫu từ vựng; **không** chỉ dựa regex để gán relation arguments phức tạp.

### 4.2 Các bước xử lý một trang

1. `raw_to_sections`: lấy title, infobox, heading, từng đoạn, link anchor, revision/source; bỏ navigation/citation markers HTML nhưng giữ link thực thể và nội dung chứng cứ.
2. `clean_text`: chuẩn Unicode, whitespace, dấu câu, thống nhất tháng/năm và mùa giải; không làm mất tín hiệu phủ định, điều kiện hoặc câu bị động.
3. `segment_sentences`: chia câu bằng spaCy; hạn chế nối cả đoạn quá dài.
4. `ner_and_linking`: spaCy NER + dictionary seed + Wikipedia anchors/QID để gắn span vào `entity_id`; tên có nhiều người trùng thì đánh dấu unresolved.
5. `infobox_extract`: trích career spell (club/year/loan), manager spell từ bảng; phân biệt đội trẻ, đội quốc gia và đội một.
6. `pattern_extract`: chạy Matcher/PhraseMatcher trên câu, tìm trigger; dùng DependencyMatcher hoặc cây phụ thuộc để lấy đúng chủ thể và đối tượng.
7. `context_check`: xác thực loại thực thể, phủ định, giả định, vai trò, ngày và sự kiện; cấm suy luận từ tin đồn, khả năng, so sánh hoặc câu hỏi.
8. `normalize_candidate`: đưa về một trong 10 loại quan hệ, chuẩn hóa chiều; lưu sentence source, rule_id, evidence_id.
9. `validate_and_dedupe`: chạy schema checks, thời gian, conflict checks, độ tin cậy, whitelist/blacklist quy tắc, gom evidence.
10. `infer_derived_edges`: chạy riêng thuật toán suy diễn đồng đội và huấn luyện từ facts **đã được chấp nhận**, không dùng câu không xác thực.

### 4.3 Hệ thống luật có thể mở rộng

Tổ chức rules dạng YAML/JSON versioned, không hardcode một khối lệnh lớn:

```yaml
# config/rules/assistant_to.yaml — ví dụ cấu trúc
relation: ASSISTANT_TO
version: 1
argument_types:
  subject: Coach
  object: Coach
patterns:
  - id: assistant_to_active_v1
    mode: token_matcher
    trigger_lemmas: [work, serve]
    phrase_tokens: [as, assistant, to]
  - id: assistant_to_passive_v1
    mode: dependency_matcher
    trigger_lemmas: [assist]
validation:
  require_resolved_entities: true
  reject_negation: true
  reject_hypothetical: true
  require_role_cue: true
review: optional
```

`phrase_tokens` chỉ là đặc tả ý tưởng, Codex phải viết parser sang spaCy `Matcher`/`DependencyMatcher` đúng API, kèm test; không giả định ví dụ này load trực tiếp bằng thư viện.

**Bộ quy tắc trọng tâm:**

- `PLAYED_FOR`: đọc bảng `Senior career`/mục Club career, kiểm tra câu `joined`, `made appearances for`; phân biệt trẻ, dự bị, national team.
- `MANAGED_CLUB`: `appointed manager`, `head coach of`, bảng Managerial career; không lấy chức trợ lý làm HLV trưởng.
- `LOANED_TO`: `joined X on loan`, `loaned to`, `season-long loan`; `returned from loan` không là sự kiện cho mượn mới.
- `TRANSFERRED_TO`: `signed for X`, `completed move to X`, `transferred to X`; reject `linked with`, `reportedly close to`, `in talks`, `rumored`, `could sign`.
- `ASSISTANT_TO`: `assistant to X`, `worked under X as assistant`, `appointed X's assistant`; xử lý bị động.
- `TACTICALLY_INFLUENCED_BY`: `was tactically influenced by X`, `modeled his style on X`, `learned tactical principles from X`; không chấp nhận `played against X`.
- `BROKERED_TRANSFER`: `agent X brokered Y's move to Z`, `negotiated the transfer of Y`; yêu cầu nhận đúng Agent vs Player và tối thiểu destination/event.
- `CONFLICTED_WITH`: `clashed with`, `had a public dispute with`, `fell out with` + bối cảnh bóng đá, không gán chỉ từ chữ `criticized` hoặc câu phủ định.

### 4.4 Vấn đề ngữ nghĩa cần xử lý bắt buộc

| Hiện tượng | Cách xử lý |
|---|---|
| Phủ định: `X did not coach Y` | chặn, không ghi cạnh |
| Giả định: `X could join Y` | chặn |
| Tin đồn: `X reportedly might move to Y` | candidate/rejected, không nhập production |
| Câu bị động: `B was assisted by A` | đúng chiều `A → ASSISTANT_TO → B` nếu có chức năng trợ lý rõ |
| Đại từ: `He then joined Chelsea` | chỉ resolve khi tham chiếu chủ ngữ trong cùng đoạn rõ ràng; nếu không thì bỏ qua, không suy đoán |
| Một người nhiều vai trò | một `Person`, nhiều labels/roles |
| CLB trùng tên và đội trẻ | entity link theo QID/team level, không merge theo string |
| Câu chứa nhiều tên | lấy subject/object theo dependency và anchor/câu; không lấy mặc định first two entities |
| Tên HLV trong quote | xác thực ai phát ngôn, đừng nhầm người trích dẫn với chủ thể |
| Bài báo nhận định chiến thuật | chỉ nhận quan hệ khi đoạn thực sự tuyên bố ảnh hưởng và có người nguồn/đích rõ |

### 4.5 Confidence tiers và human-in-the-loop

- `structured_high`: nguồn bảng hoặc bản ghi đội hình chính xác + thời gian nhất quán.
- `rule_high`: NER/linking rõ + pattern mạnh + không có phủ định/tin đồn.
- `needs_review`: quan hệ ngữ nghĩa trừu tượng, báo chí, agent/broker/conflict, thiếu thời gian hoặc tên mơ hồ.
- `reviewed`: thành viên nhóm đã kiểm tra nguồn và ghi nhãn `correct`, `incorrect`, `uncertain`.

Giai đoạn đầu chỉ nhập production nếu `accepted` qua rule mạnh hoặc `reviewed`. Các loại `TACTICALLY_INFLUENCED_BY`, `BROKERED_TRANSFER`, `CONFLICTED_WITH` mặc định require manual review trước khi publish. Không tự xem `confidence_tier=rule_high` là xác suất đúng >90%.

---

## 5. SUY DIỄN QUAN HỆ CÓ KIỂM SOÁT

### 5.1 `TEAMMATE_OF`

- Đầu vào: `roster_membership(player_id, club_id, season_id, squad_level='senior', source_url, roster_status)` hoặc khoảng thời gian của Senior Career có độ chính xác đủ tốt.
- Chỉ tạo cạnh khi cả hai cùng **roster đội một** của cùng CLB, cùng season được nguồn xác nhận; không chỉ từ hai career histories mơ hồ.
- Gom cặp không hướng `(min(player_a,player_b), max(...))`; gom mùa theo club; ghi `shared_seasons_count`, danh sách `seasons`, evidence của hai roster memberships.
- Nếu chỉ dữ liệu lịch sử năm và không rõ đội một/loan: không suy ra; đưa vào `unresolved_roster`.
- **Không tạo edge nếu hai người chơi tại cùng CLB nhưng ở hai thời kỳ không trùng nhau.**

### 5.2 `COACHED_PLAYER`

- Đầu vào: `manager_spells` và `roster_membership` đã chấp nhận, có cùng `club_id`, phần giao thời gian đủ rõ.
- Theo dữ liệu từng mùa: quan hệ có nghĩa `Coach là HLV trưởng của đội một trong mùa mà Player thuộc đội một` — không đồng nghĩa Coach trực tiếp hướng dẫn từng buổi hoặc cho ra sân.
- Yêu cầu ít nhất một overlap được xác minh; không suy từ thời điểm khác nhau trong cùng năm nếu thiếu chứng cứ giao nhau.
- Dùng `managerial_spell_id` phân biệt nhiều nhiệm kỳ, gom theo cặp+CLB+nhiệm kỳ.

### 5.3 Chặn suy diễn vòng tròn

- Không lấy `TEAMMATE_OF` để tạo ngược `PLAYED_FOR` khi thiếu nguồn gốc.
- Không dùng `COACHED_PLAYER` suy ngược `MANAGED_CLUB` nếu chưa có manager spell hợp lệ.
- Không dùng quan hệ ảnh hưởng chiến thuật để suy ra trợ lý HLV, hay ngược lại.
- Không suy ra rằng một người môi giới giao dịch chỉ vì họ là đại diện lâu năm của cầu thủ.

---

## 6. THIẾT KẾ REPOSITORY — CẤU TRÚC PHẢI TẠO

```text
football-relation-kg/
├── README.md
├── PROJECT_PLAN.md                 # liên kết tới bản canonical trong docs/planning
├── pyproject.toml                  # project metadata + dependencies, tool settings
├── uv.lock / requirements.lock     # chọn 1, pin phiên bản thực tế
├── .env.example
├── .gitignore
├── Makefile
├── docker-compose.yml             # Neo4j bản được xác nhận tương thích
├── config/
│   ├── project.yaml                # mùa giải, ngưỡng, đường dẫn, batch sizes
│   ├── seeds.yaml                  # Wikipedia seed URLs
│   ├── entity_aliases.yaml         # curated aliases / exceptional cases
│   ├── stop_patterns.yaml          # denylist rumor/hypothetical/negation
│   └── rules/
│       ├── played_for.yaml
│       ├── managed_club.yaml
│       ├── loaned_to.yaml
│       ├── transferred_to.yaml
│       ├── assistant_to.yaml
│       ├── tactically_influenced_by.yaml
│       ├── brokered_transfer.yaml
│       └── conflicted_with.yaml
├── apps/                            # ứng dụng sản phẩm có build riêng
├── src/football_kg/
│   ├── __init__.py
│   ├── cli.py                       # Typer/argparse unified CLI
│   ├── config.py                    # validated settings
│   ├── logging_config.py
│   ├── console/                     # console cục bộ và static assets
│   ├── models/
│   │   ├── entity.py
│   │   ├── evidence.py
│   │   ├── membership.py
│   │   ├── relation.py
│   │   └── enums.py
│   ├── ingestion/
│   │   ├── mediawiki_client.py
│   │   ├── seed_discovery.py
│   │   ├── crawler.py
│   │   └── cache.py
│   ├── preprocessing/
│   │   ├── wiki_parser.py
│   │   ├── infobox_parser.py
│   │   ├── text_cleaner.py
│   │   ├── time_normalizer.py
│   │   └── roster_parser.py
│   ├── nlp/
│   │   ├── pipeline.py
│   │   ├── entity_linker.py
│   │   ├── matcher_rules.py
│   │   ├── argument_extractor.py
│   │   ├── negation_filter.py
│   │   └── context_validator.py
│   ├── extraction/
│   │   ├── structured_relations.py
│   │   ├── text_relations.py
│   │   ├── teammate_inference.py
│   │   ├── coach_player_inference.py
│   │   ├── resolver.py
│   │   ├── deduplicator.py
│   │   └── quality_gates.py
│   ├── storage/
│   │   ├── parquet_store.py
│   │   ├── export_graph.py
│   │   ├── neo4j_client.py
│   │   ├── neo4j_importer.py
│   │   └── neo4j_schema.cypher
│   ├── analysis/
│   │   ├── statistics.py
│   │   ├── export_visuals.py
│   │   ├── projections.py
│   │   ├── centrality.py
│   │   ├── communities.py
│   │   └── link_prediction_baseline.py
│   └── evaluation/
│       ├── sampling.py
│       ├── annotation_io.py
│       ├── precision_report.py
│       └── error_analysis.py
├── data/
│   ├── raw/.gitkeep
│   ├── interim/.gitkeep
│   ├── processed/.gitkeep
│   └── samples/                   # sample hợp lệ, nhỏ, không vi phạm bản quyền
├── tests/
│   ├── fixtures/                 # chỉ sử dụng trong tests, không nhập production
│   ├── test_wiki_parser.py
│   ├── test_entity_linker.py
│   ├── test_rule_matcher.py
│   ├── test_negation.py
│   ├── test_temporal_inference.py
│   ├── test_deduplication.py
│   ├── test_storage.py
│   ├── test_graph_integrity.py
│   └── test_pipeline_smoke.py
├── scripts/
│   ├── run_fixture_demo.sh
│   ├── run_production_pipeline.sh
│   └── check_neo4j_gds.sh
├── docs/
│   ├── README.md
│   ├── architecture/
│   │   ├── DATA_DICTIONARY.md
│   │   ├── RELATION_ONTOLOGY.md
│   │   ├── NLP_RULES.md
│   │   └── GRAPH_ALGORITHMS.md
│   ├── data/
│   │   └── DATA_SOURCES.md
│   ├── operations/
│   │   └── ARTICLE_INSPECTOR.md
│   ├── planning/
│   │   ├── PROJECT_PLAN.md
│   │   ├── PROGRESS.md
│   │   ├── REPORT_OUTLINE.md
│   │   └── TEAM_ASSIGNMENTS.md
│   └── quality/
│       └── EVALUATION.md
└── outputs/
    ├── metrics/.gitkeep
    ├── plots/.gitkeep
    ├── queries/.gitkeep
    ├── annotations/.gitkeep
    └── logs/.gitkeep
```

**Chú ý:** `TEAMMATE_OF` và `COACHED_PLAYER` là rule inference, không cần YAML NLP để suy diễn. Đảm bảo thực hiện đủ 10 loại qua 8 rules NLP/structured + 2 derived rules; tổng số loại từ thực tế cần đo sau import.

---

## 7. LƯU TRỮ NEO4J VÀ TRUY VẤN ĐỒ THỊ

### 7.1 Khởi tạo hệ thống

- Dùng Neo4j Community qua Docker Compose nếu phù hợp; chọn một cặp Neo4j + GDS **đã kiểm tra tương thích**, GDS có thể cài riêng cho phân tích cuối kỳ.
- Mật khẩu và địa chỉ DB phải lấy từ `.env`, **không commit mật khẩu** vào source.
- Tất cả nút có `:Entity` + `entity_id` ổn định; mười relationship types viết hoa cố định.
- Crawler và importer phải tách nhau; nếu Neo4j chưa bật vẫn sinh được `nodes.parquet`, `edges.parquet`, `evidence.parquet` và báo cáo đếm.
- Thêm `neo4j` Python driver; các câu lệnh dùng parameter, không nối trực tiếp tên/URL chưa kiểm chứng vào Cypher.

### 7.2 Constraints mẫu

```cypher
CREATE CONSTRAINT entity_id_unique IF NOT EXISTS
FOR (e:Entity) REQUIRE e.entity_id IS UNIQUE;

CREATE INDEX person_name_idx IF NOT EXISTS
FOR (p:Person) ON (p.name);

CREATE INDEX club_name_idx IF NOT EXISTS
FOR (c:Club) ON (c.name);
```

`edge_id` phải được tạo một cách deterministic. Với từng relationship type, có thể tạo uniqueness constraint theo `edge_id` nếu phiên bản Neo4j sử dụng hỗ trợ; nếu không, bảo đảm `MERGE` idempotent và unit test sau import. Không sử dụng APOC làm dependency bắt buộc.

### 7.3 Nhập dữ liệu

Pseudocode (Codex triển khai thực tế theo batch và từng type):

```cypher
UNWIND $rows AS row
MATCH (a:Entity {entity_id: row.source_id})
MATCH (b:Entity {entity_id: row.target_id})
MERGE (a)-[r:ASSISTANT_TO {edge_id: row.edge_id}]->(b)
SET r.start_date = row.start_date,
    r.end_date = row.end_date,
    r.method = row.method,
    r.source_urls = row.source_urls,
    r.evidence_refs = row.evidence_refs,
    r.verification_status = row.verification_status;
```

Đoạn trên chỉ minh họa cho `ASSISTANT_TO`; dispatcher trong Python phải dùng **whitelist 10 loại quan hệ** để chọn template tương ứng (không inject kiểu cạnh từ string người dùng). `TEAMMATE_OF` luôn nhập theo cặp ID đã chuẩn hóa.

### 7.4 Kiểm tra tính toàn vẹn sau nhập

```cypher
// Tổng số nút, cạnh
MATCH (e:Entity) RETURN count(e) AS total_nodes;
MATCH ()-[r]->() RETURN count(r) AS total_edges;

// Phân bố cạnh theo quan hệ
MATCH ()-[r]->()
RETURN type(r) AS relation_type, count(r) AS edges
ORDER BY edges DESC;

// Số lượng theo loại thực thể
MATCH (n:Entity)
RETURN n.entity_type AS entity_type, count(n) AS nodes
ORDER BY nodes DESC;

// Số lượng nút cô lập
MATCH (n:Entity)
WHERE NOT (n)--()
RETURN count(n) AS isolated_nodes;

// Cạnh thiếu nguồn và thiếu provenance
MATCH ()-[r]->()
WHERE r.source_urls IS NULL OR size(r.source_urls) = 0
RETURN type(r) AS relation_type, count(r) AS missing_source;
```

Script `analyze stats` phải in thêm: thành phần liên thông, số nút thực sự tham gia quan hệ, density trên social projection, degree distribution, top 20 người theo degree, edge counts theo extraction method, source domains, year/season, số `rejected` theo lý do.

### 7.5 GDS projection và fallback NetworkX

- **Không chạy mọi thuật toán trên toàn bộ heterogeneous graph một cách thiếu ý nghĩa.**
- `social_people`: `Person` nối qua `TEAMMATE_OF`, `COACHED_PLAYER`, `ASSISTANT_TO`; dùng phiên bản không hướng phục vụ Louvain/Betweenness nếu mục tiêu là connectivity, và giải thích việc bỏ chiều.
- `coach_influence`: chỉ `Coach` qua `ASSISTANT_TO`, `TACTICALLY_INFLUENCED_BY`, giữ hướng để phân tích ai ảnh hưởng ai.
- `club_movement`: Player–Club và transfer/loan, dùng riêng cho phân tích dòng chuyển dịch, không lẫn với mạng quan hệ cá nhân.
- Nếu DB chưa có GDS, `analysis/*.py` phải load export edges rồi chạy NetworkX cho degree, betweenness, community detection, shortest path và link prediction topological (trong giới hạn quy mô).
- Với mạng nhiều quan hệ, phải nêu trọng số và giả định nếu gộp cạnh. Bản baseline dùng không trọng số; không tự gán mức độ ảnh hưởng bằng số tùy ý.

---

## 8. CÁC THUẬT TOÁN ĐỒ THỊ CHO BÀI TẬP CUỐI KỲ

Đây là **giai đoạn 2** nhưng phải chuẩn bị dữ liệu/schema từ đầu. Không dùng LLM để phân tích hoặc dự đoán.

### 8.1 Bộ bắt buộc ưu tiên

| Thuật toán | Mạng áp dụng | Câu hỏi | Đầu ra |
|---|---|---|---|
| Degree Centrality | social_people | Ai có nhiều quan hệ với người khác? | top 20, histogram |
| Betweenness Centrality | social_people | Ai kết nối những cộng đồng ít liên hệ? | top 20 + ego network |
| Louvain Community Detection | social_people | Có những cộng đồng cầu thủ–HLV nào? | community_id, size, modularity, network visualization |
| Shortest Path | social_people hoặc coach_influence | Hai người liên quan qua chuỗi nào? | đường đi, giải thích từng cạnh |

### 8.2 Thuật toán mở rộng

- PageRank trên một **projection có hướng và có ý nghĩa** (ví dụ đồ thị HLV–HLV ảnh hưởng chiến thuật). Thử nghiệm chỉ khi số cạnh đủ để có kết quả ổn định; không dùng PageRank “tầm ảnh hưởng chiến thuật” trên Player→Club chung.
- Link Prediction baseline: Common Neighbors, Jaccard, Adamic–Adar hoặc Resource Allocation; chỉ chạy trên **mạng vô hướng cùng loại thực thể** (ví dụ mạng đồng đội hoặc mạng người–người), không dự đoán lẫn kiểu cạnh nếu chưa thiết kế bài toán phân loại đa quan hệ.

### 8.3 Thiết kế đánh giá Link Prediction

1. Xác định rõ target (ví dụ dự đoán `TEAMMATE_OF` mới, KHÔNG nói là dự đoán `TACTICALLY_INFLUENCED_BY`).
2. Chia dữ liệu theo thời gian nếu có đủ mốc năm, ví dụ train đến 2021/22, validation 2022/23, test 2023/24–2024/25; chỉ xét edge **lần đầu xuất hiện** sau mốc train làm positive mới.
3. Xây dựng train graph **chỉ từ dữ liệu trước cutoff**. Không dùng quan hệ tương lai, roster tương lai, những features phái sinh từ test edges hoặc clique có tương lai. Nếu không thể làm temporal split đáng tin, làm random edge split và công bố giới hạn.
4. Negative samples là cặp không có cạnh quan sát trong thời gian đánh giá; ghi rõ **không quan sát ≠ khẳng định không tồn tại**. Tạo bằng random seed cố định, bảo đảm không trùng positive.
5. Đánh giá AP, ROC-AUC và Precision@K; với dữ liệu mất cân bằng, ưu tiên AP/Precision@K hơn chỉ accuracy. Chạy baseline đơn giản trước khi dùng ML dự đoán.
6. Kết quả chỉ là **candidate links**, không nhập làm fact/edge thực vào production graph cho đến khi đối chứng được.
7. Không dùng bài toán dự đoán `TEAMMATE_OF` từ cùng roster trong cùng kỳ nếu cạnh đã được tạo **tất định** từ chính roster đó; điều này chỉ kiểm tra quy tắc đã có, không phải dự đoán mới.

### 8.4 Báo cáo kết quả thuật toán

Với mỗi thuật toán, xuất `config`, số nút/cạnh projection, các tham số, runtime, bảng kết quả, biểu đồ, cách giải thích, hạn chế. Cần ghi rõ thời điểm cắt dữ liệu và phương pháp tạo graph projection.

---

## 9. KIỂM THỬ, NHÃN GOLD VÀ ĐÁNH GIÁ CHẤT LƯỢNG

### 9.1 Unit tests bắt buộc

- Infobox parser đọc `Senior career`, `Managerial career`, `(loan)`, dấu `–`, tên CLB có dấu và link Wikipedia.
- NER/linking: hai người cùng tên, alias có dấu, tên CLB/đội trẻ/đội một, người vừa là Player vừa là Coach.
- Rule extraction: active/passive assistant, chuyển nhượng xác nhận, cho mượn, tranh chấp, phủ định, conditional, multi-entity sentence.
- Date normalization: seasons `2015–16`, `2015/16`, ngày đầy đủ, ngày chưa xác định; không biến năm thành ngày chắc chắn.
- Temporal inference: cùng CLB cùng mùa tạo teammate; khác mùa không tạo; cùng năm nhưng không có overlap rõ không tạo.
- Dedupe: cùng cạnh hai nguồn gộp evidence; rerun không tăng số cạnh; cặp teammate đảo thứ tự vẫn 1 edge.
- Graph integrity: không orphan endpoints, không `source_id == target_id`, type constraints đúng, source/evidence không rỗng.
- Offline smoke test: từ fixtures → accepted relations → export → stats, không cần Internet; Neo4j import test tùy DB test availability.

### 9.2 Fixtures tích cực và tiêu cực minh họa

| Câu fixture (hư cấu) | Dự kiến |
|---|---|
| `Coach Alpha served as assistant to Coach Beta.` | Có thể tạo `ASSISTANT_TO` nếu cả hai resolve thành Coach |
| `Coach Beta was assisted by Coach Alpha in the first-team coaching staff.` | Cùng chiều với ví dụ trên |
| `Player Alpha joined Club Beta on loan.` | `LOANED_TO`, không tự tạo `TRANSFERRED_TO` |
| `Player Alpha might sign for Club Beta.` | Reject |
| `Coach Alpha was not an assistant to Coach Beta.` | Reject |
| `Coach Alpha was influenced tactically by Coach Beta.` | `TACTICALLY_INFLUENCED_BY` candidate, cần review |
| `Player A joined Club X in 2015; Player B joined Club X in 2023.` | Không tạo `TEAMMATE_OF` nếu không có roster overlap |
| `Agent Z reportedly brokered a move, sources claim.` | Chưa đủ định danh player/destination: reject |

**Chú ý:** fixtures tạo để test logic, không được đưa vào thống kê mạng thực tế.

### 9.3 Quy trình gold annotation không LLM

- Sinh `outputs/annotations/to_review.csv` với `candidate_id`, `relation_type`, `head`, `tail`, `evidence_sentence`, `source_url`, `source_section`, `label`, `reviewer`, `reason`.
- Lấy mẫu **phân tầng**: mục tiêu 20 cạnh/loại hoặc toàn bộ nếu loại hiếm, tổng khoảng 200 mẫu khi khả thi; báo cáo số lượng thực tế của từng tầng.
- Hai người đánh giá độc lập một tập giao nhau để ghi disagreement; kết luận bằng kiểm tra lại URL, ghi nhãn `correct/incorrect/uncertain` và nguyên nhân.
- Tính precision tổng có trọng số theo số cạnh từng loại (**micro/estimated weighted precision**) và trung bình precision theo type (**macro precision**); không lấy 200 mẫu cân bằng rồi tuyên bố tỷ lệ chính xác đại diện toàn mạng khi chưa cân trọng số.
- Báo cáo khoảng tin cậy (Wilson) cho precision chung nếu sampling hợp lệ; tách riêng `uncertain` và công bố chính sách xử lý (`exclude` hoặc `count as error`, không thay đổi sau khi biết kết quả).
- Để đo Recall/F1: xây tập đoạn văn được gán nhãn **mọi** quan hệ hiện diện (kể cả hệ thống không phát hiện) và tính recall theo relation type. Không lấy chỉ các candidate rồi tính recall.
- Giai đoạn nộp 11/11: chạy sample sơ bộ, công bố số đo và giới hạn. Cuối kỳ: hướng đến precision ≥90% và báo cáo đầy đủ.

### 9.4 Báo cáo lỗi bắt buộc

- `entity_linking_error`, `wrong_direction`, `wrong_relation_type`, `negation_error`, `temporal_mismatch`, `speculative_news`, `unsupported_claim`, `duplicate_edge`, `insufficient_context`.
- Xuất thống kê lỗi theo relation, nguồn, extractor rule; ưu tiên sửa lỗi nhiều nhất.
- Với relation khó hiếm, nên giữ precision cao và chấp nhận recall thấp ở giai đoạn đầu, **nhưng phải báo rõ recall chưa đo hoặc còn thấp**.

---

## 10. CLI, CẤU HÌNH VÀ KHẢ NĂNG TÁI LẬP

### 10.1 Lệnh CLI cần hỗ trợ (giao diện kỳ vọng)

Codex có thể dùng `Typer` để cài CLI `python -m football_kg.cli`; cú pháp mong muốn:

```bash
# 0. Tạo môi trường và cài model spaCy theo README
python -m spacy download en_core_web_sm

# 1. Khởi tạo seed list từ file cấu hình
python -m football_kg.cli seeds discover --config config/project.yaml

# 2. Crawl Wikipedia theo seed, có thể giới hạn chạy thử
python -m football_kg.cli crawl wikipedia --limit 30 --resume

# 3. Tiền xử lý
python -m football_kg.cli preprocess --input data/raw

# 5. NER/linking và trích xuất facts từ bảng Infobox
python -m football_kg.cli extract structured

# 6. Trích xuất NLP không LLM
python -m football_kg.cli extract text --rules config/rules

# 7. Suy diễn có thời gian + kiểm tra + export
python -m football_kg.cli infer social
python -m football_kg.cli validate
python -m football_kg.cli export graph --format parquet
python -m football_kg.cli export graph --format csv

# 8. Nhập Neo4j, in thống kê
python -m football_kg.cli neo4j init
python -m football_kg.cli neo4j import --batch-size 500
python -m football_kg.cli analyze stats

# 9. Tạo file đánh giá thủ công / tổng hợp nhãn
python -m football_kg.cli evaluate sample --target 200 --seed 42
python -m football_kg.cli evaluate score --annotations outputs/annotations/reviewed.csv

# 10. Chạy demo offline không cần crawl
bash scripts/run_fixture_demo.sh
```

Các lệnh trên là **hợp đồng CLI cần triển khai**, không mặc định đã tồn tại. Khi Codex hoàn tất, nếu thay đổi tên lệnh phải cập nhật README và script tương ứng. Tất cả lệnh xử lý lưu báo cáo summary JSON/CSV và exit code khác 0 khi gặp lỗi nghiêm trọng.

### 10.2 `config/project.yaml` đề nghị

```yaml
project:
  name: football-relation-kg
  start_season: "2015/16"
  end_season: "2024/25"
  primary_language: en
  extraction_method: spacy_rules_only
  use_llm: false

quality:
  target_nodes: 2000
  target_edges: 5000
  target_populated_relations: 10
  precision_goal: 0.90
  require_evidence: true
  reject_uncertain_entity_link: true

crawl:
  min_delay_seconds: 1.0
  retries: 5
  timeout_seconds: 30
  use_cache: true
  maxlag_seconds: 5

nlp:
  spacy_model: en_core_web_sm
  process_batch_size: 100
  enable_coreference_guessing: false

inference:
  teammate_requires_confirmed_senior_roster: true
  coach_player_requires_verified_overlap: true
  aggregate_teammates_by_club: true

output:
  data_dir: data
  output_dir: outputs
```

Các ngưỡng delay/batch-size là đề xuất cấu hình khởi đầu, phải tinh chỉnh phù hợp hành vi thực tế của API, không xem là mức giới hạn chính thức.

### 10.3 `.env.example`

```dotenv
WIKI_USER_AGENT=FootballKGStudentProject/0.1 (YOUR_CONTACT_EMAIL)
NEO4J_URI=bolt://localhost:7687
NEO4J_USER=neo4j
NEO4J_PASSWORD=CHANGE_ME
NEO4J_DATABASE=neo4j
LOG_LEVEL=INFO
```

Không tự chèn email, token hoặc thông tin cá nhân thật trong repo. Git ignore `.env`, cache, DB volumes, báo copyrighted, logs và artifacts lớn.

---

## 11. PHÂN CÔNG NHÓM (ĐIỀN TÊN THỰC TẾ)

| Vai trò | Trách nhiệm chính | Đầu ra |
|---|---|---|
| Member A — Data ingestion | seeds, API, cache, Wikipedia parser, source policy | `ingestion/`, nguồn thô + metadata |
| Member B — NLP | spaCy NER/linking, Matcher/DependencyMatcher, xử lý ngữ nghĩa | `nlp/`, rules, unit tests |
| Member C — Graph engineering | schema, suy diễn theo thời gian, Neo4j import, integrity tests | `extraction/`, `storage/`, graph |
| Member D — Analytics & reporting | thống kê mạng, gold annotations, visualization, báo cáo | `analysis/`, `evaluation/`, docs |

Nếu ít hơn 4 thành viên, gộp vai trò theo khả năng. `docs/planning/TEAM_ASSIGNMENTS.md` cần ghi **tên và phần việc thật**; đừng điền tên hoặc kết quả giả.

---

## 12. THỐNG KÊ VÀ HÌNH MINH HỌA CẦN CÓ CHO BÁO CÁO

Dưới `outputs/metrics/` xuất ít nhất:

- `crawl_summary.json`: số URL thành công, thất bại, lỗi giới hạn truy cập, nguồn, revision IDs.
- `entity_summary.csv`: số Person/Club, số role Player/Coach/Agent, tỷ lệ resolved QID.
- `relation_summary.csv`: 10 type, số candidates, accepted, reviewed, rejected, số edge thực sau dedupe.
- `source_summary.csv`: nguồn đóng góp quan hệ, số URL, evidence coverage.
- `graph_summary.json`: tổng nút, tổng cạnh, thành phần liên thông, isolates, degree statistics, density theo đúng projection.
- `annotation_summary.json`: số manual samples, precision theo type, mẫu không chắc, khoảng tin cậy nếu hợp lệ.
- `temporal_summary.csv`: số quan hệ theo từng season/year và temporal precision.

Dưới `outputs/plots/` xuất hình PNG/SVG:

1. Bar chart số nút theo loại thực thể.
2. Bar chart số cạnh theo quan hệ, tuyệt đối và tỷ lệ.
3. Degree histogram hoặc log-scale distribution có chú thích.
4. Visual graph subnet 100–300 nút được chọn **có tiêu chí chọn**, phân màu Player/Coach/Club.
5. Hình social_people Louvain khi giai đoạn 2 hoàn tất.
6. Biểu đồ nguồn/verification_status hoặc nguồn gốc extraction.

Không chỉ chụp hình Neo4j với hàng nghìn nút chồng lên nhau; chọn subgraph có tiêu chí và diễn giải.

---

## 13. BỐ CỤC BÀI BÁO CÁO ≥10 TRANG

| Mục | Nội dung cần có | Trang dự kiến |
|---|---|---:|
| 1. Giới thiệu | bối cảnh, câu hỏi nghiên cứu, phạm vi EPL, giới hạn thời gian | 1 |
| 2. Phân công nhóm | người phụ trách, module, bằng chứng đóng góp | 0,5 |
| 3. Thiết kế đồ thị | 3 loại nút logic/roles, 10 quan hệ, schema, ví dụ hợp lệ và không hợp lệ | 2 |
| 4. Stack công nghệ và nguồn | MediaWiki API, Wikipedia, spaCy, Neo4j, bản quyền/crawl etiquette | 1,5 |
| 5. Pipeline xử lý dữ liệu | crawl, tiền xử lý, linking, NER, Matcher, DependencyMatcher, temporal inference, QA | 2 |
| 6. Kết quả và thống kê | đếm thật, breakdown, network measures, ảnh graph, thảo luận | 2 |
| 7. Hạn chế và kết luận | coverage, lỗi, mức precision đã đo, kế hoạch thuật toán cuối kỳ | 1 |
| Phụ lục | GitHub, schema, một số query Cypher, citation URLs, setup, rule examples | khi cần |

Đánh dấu rõ: **những con số là kết quả chạy thực tế**, có thể tái hiện bằng CLI hoặc query. Không viết sẵn chỉ tiêu như thể đã đạt. Nếu thiếu một loại relation, nêu lý do và hướng khắc phục.

---

## 14. RỦI RO, GIẢI PHÁP VÀ THỨ TỰ ƯU TIÊN

| Rủi ro | Hậu quả | Giảm thiểu |
|---|---|---|
| “2000 nghìn” không rõ nghĩa | hiểu nhầm KPI | hỏi xác nhận giảng viên; giữ target 2.000 đang làm việc |
| Wikipedia không đủ 2.000 entity liên quan | thiếu nodes | mở rộng có kiểm soát đến cầu thủ liên quan chuyển nhượng và HLV/assistant có nguồn, không thêm người không kết nối |
| 10 loại quan hệ khó có đủ dữ liệu | thiếu populated types | seed targeted articles có nguồn, manual review, thêm optional relations **nếu được đồng ý**, không bịa |
| NER nhận dạng sai tên | sai cạnh | entity dictionary + QID + loại ambiguous candidate |
| Quan hệ thời gian bị suy diễn sai | teammate/coach bị lỗi hàng loạt | roster theo mùa + manager spell verified, unit tests boundary |
| Rule matcher bỏ sót cách diễn đạt | Recall thấp | mở rộng patterns từ error analysis, chạy benchmark; không chuyển sang LLM |
| Tin đồn chuyển nhượng | false positive | blacklist modal/rumor cues; dùng nguồn xác nhận |
| Dữ liệu nhiều bản quyền | không thể public repo | chỉ commit metadata, trích ngắn và URLs; tách cached restricted content |
| API bị rate-limit | crawl đứt giữa chừng | checkpoint, delay, backoff, cache, retry tuần tự |
| Neo4j/GDS version mismatch | thuật toán cuối kỳ không chạy | pin phiên bản tương thích sau kiểm tra; NetworkX fallback |
| Quá tập trung đồng đội | graph nhiều cạnh nhưng ít đa dạng | quan sát tỷ trọng edge, ưu tiên nguồn cho quan hệ nghề nghiệp |
| Data leakage link prediction | báo cáo accuracy ảo | split thời gian, kiểm tra negative samples, không dùng dữ liệu tương lai |
| Thời gian còn ngắn | không kịp test/báo cáo | hoàn thành pipeline MVP trước; khóa thay đổi gần hạn |

**Ưu tiên P0:** lấy dữ liệu có nguồn → 3 quan hệ cấu trúc → xuất nodes/edges → Neo4j → thống kê.  
**P1:** suy diễn có thời gian `TEAMMATE_OF`, `COACHED_PLAYER`; trích xuất rules cho các quan hệ chuyển nhượng/trợ lý.  
**P2:** quan hệ hiếm, đánh giá sâu và 4 thuật toán cơ sở.  
**P3:** Link Prediction/experiment cuối kỳ.

---

## 15. MILESTONES TỪ 02/11 ĐẾN 11/11/2026

> Những mốc này là kế hoạch triển khai, không phải lời khẳng định công việc đã hoàn thành. Nếu một bước bị chặn vì nguồn dữ liệu, ghi blocker và chuyển sang việc không phụ thuộc.

### M0 — 02/11: Khởi tạo và chuẩn bị

- [ ] Tạo repo cấu trúc mục 6, README, `.env.example`, lint/test settings.
- [ ] Viết `RELATION_ONTOLOGY.md`, schema Pydantic/Parquet, graph ID strategy.
- [ ] Chốt 10 seasons, chuẩn bị `seeds.yaml`, thử API 3 trang người và 2 trang CLB.
- [ ] Xác nhận với giảng viên cách hiểu 2.000/2 triệu nút và phạm vi ngoại lệ.

**Done khi:** test offline nhỏ chạy, không phụ thuộc Neo4j và không mất metadata nguồn.

### M1 — 03–04/11: Dữ liệu Wikipedia có thể tái lập

- [ ] Viết MediaWiki client có retry, cache, checkpoints.
- [ ] Tách section, link, Infobox; trích được Player, Club, Coach, career/manager spells.
- [ ] Có ít nhất một pipeline chạy với `--limit` và tạo Parquet chuẩn.
- [ ] Thống kê nguồn đã crawl thành công/thất bại; không cam kết số bản ghi cụ thể khi chưa chạy.

**Done khi:** crawl + parse smoke test thực trên một tập trang có thật và chạy lại không tải lại toàn bộ.

### M2 — 05–06/11: NER và relation extraction không LLM

- [ ] spaCy + dictionary linking theo QID; các từ vựng loan/transfer/assistant.
- [ ] 8 nhóm luật structured/text được triển khai cùng negative fixtures.
- [ ] Có output candidates, rejected reasons, evidence provenance.
- [ ] Trích xuất `roster_records` theo mùa có nguồn; khi thiếu roster thì không tự giả định.

**Done khi:** chạy được trên fixture và có candidate thực từ bài Wikipedia.

### M3 — 07–08/11: Temporal inference + Neo4j

- [ ] Suy diễn `TEAMMATE_OF`, `COACHED_PLAYER` từ overlap xác thực.
- [ ] Quality gates, dedupe, canonical IDs, export gold.
- [ ] Docker Neo4j, constraints, importer theo batch và script integrity.
- [ ] Chạy lại import không làm tăng các đếm vì trùng.

**Done khi:** một graph có quan hệ thật, link bằng nguồn và query thống kê chạy được.

### M4 — 09/11: Mở rộng có kiểm soát + kiểm tra

- [ ] Crawl thêm pages/targeted sources cho các quan hệ thiếu.
- [ ] Sinh `relation_summary.csv`; so target `nodes ≥2000`, `edges ≥5000`, `types ≥10`.
- [ ] Lấy mẫu đánh giá, sửa false positives nghiêm trọng.
- [ ] Xuất plots và snapshot graph đã lọc.

**Done khi:** có báo cáo đo thật, những loại thiếu/khó được đánh dấu rõ, không chế dữ liệu.

### M5 — 10–11/11: Report và bàn giao

- [ ] Hoàn thiện báo cáo ≥10 trang, link GitHub, nguồn tham khảo.
- [ ] README setup và reproducibility, hướng dẫn CLI, DB setup/import.
- [ ] Tests smoke/unit, kiểm tra secrets và copyright, xuất CSV/Parquet sample.
- [ ] Kiểm tra checklist nghiệm thu; freeze nguồn/code trước thời hạn nộp.

**Done khi:** người khác clone repo, cài dependencies, chạy fixture demo rồi làm theo README để tái tạo pipeline với dữ liệu thật.

### Sau 11/11 — Chuẩn bị cuối kỳ

- [ ] Làm gold corpus độc lập và đánh giá precision theo từng type, recall/F1 nếu có tập gán nhãn đủ.
- [ ] Benchmark cải tiến rules và entity linking đến mục tiêu ≥90% precision.
- [ ] Projection social/coach/club; Degree, Betweenness, Louvain, Shortest Path.
- [ ] Thử Link Prediction baseline có đánh giá leakage và split thời gian.
- [ ] Báo cáo thuật toán kèm biểu đồ, ví dụ giải thích và hạn chế.

---

## 16. ACCEPTANCE TESTS — CODEx KHÔNG ĐƯỢC BỎ QUA

### A. Smoke test offline (bắt buộc)

- [ ] `pytest -q` chạy qua fixture hợp lệ, không cần Internet.
- [ ] `bash scripts/run_fixture_demo.sh` sinh `nodes`, `edges`, `evidence`, `metrics` trong thư mục **demo** riêng.
- [ ] Khi chạy hai lần trên cùng fixture, cùng count/hash IDs, không duplicate edges.
- [ ] Quan hệ bị phủ định, tin đồn, câu đa thực thể mơ hồ đều bị loại.
- [ ] Cặp không cùng roster không được tạo teammate.

### B. Test live tối thiểu (bắt buộc khi có Internet)

- [ ] Thử 3–10 Wikipedia pages được cấu hình, lưu đúng revision/source, không mất bảng career.
- [ ] Cùng URL/revision được cache; xử lý trang lỗi mà không mất checkpoint.
- [ ] Có bản ghi accepted **từ nguồn thật**, mọi edge có provenance hợp lệ.

### C. Neo4j integrity (bắt buộc khi có DB)

- [ ] Không có edges bị mồ côi khi import.
- [ ] Node IDs không trùng, cùng person hai role không thành hai nút.
- [ ] Các quan hệ 10 type nằm trong whitelist; endpoint types hợp lệ.
- [ ] Repeat import giữ nguyên số nút/cạnh.
- [ ] `relation_summary.csv` khớp số loại/cạnh trong graph.

### D. Report honesty (bắt buộc)

- [ ] Mọi thống kê ghi thời điểm chạy, commit hash và cấu hình scope.
- [ ] Không có KPI hardcode; không công bố precision ≥90% nếu chưa có manual labels thật.
- [ ] Nêu đủ số quan hệ populated; với loại vắng dữ liệu, nêu rõ.
- [ ] Không tồn tại LLM API/import/dependency trong extraction pipeline.

---

## 17. ĐẦU RA SAU KHI CODEX TRIỂN KHAI

**Để người sử dụng có thể nộp/kiểm tra**, repository tối thiểu có:

1. Source code đầy đủ kèm tests và cách chạy trên fixture offline / dữ liệu thật.
2. `nodes.csv`, `edges.csv` hoặc Parquet tương ứng, và `evidence.parquet`/metadata có đường dẫn nguồn; các file lớn có thể nằm ngoài GitHub và có hướng dẫn tái tạo.
3. Neo4j graph có schema, constraints, 10 quan hệ và bảng phân bố khi dữ liệu đáp ứng.
4. Script thống kê và hình minh họa kèm kết quả chạy có timestamp.
5. Bản báo cáo ≥10 trang có bảng phân công nhóm và link GitHub.
6. Script GDS/NetworkX để mở rộng cho Degree, Betweenness, Louvain, Shortest Path và Link Prediction baseline về sau.
7. `docs/planning/PROGRESS.md` liệt kê milestone hoàn thành/chưa hoàn thành, blocker và các số liệu có thật.

### Định nghĩa chất lượng triển khai

Mục tiêu dự án không chỉ là “có đủ 5.000 cạnh”, mà là khi chọn bất kỳ cạnh nào trong cơ sở dữ liệu, người đọc có thể trả lời được: **Hai thực thể nào? Quan hệ chính xác là gì? Xảy ra khi nào? Căn cứ từ đâu? Nó được trích xuất bằng luật nào hoặc suy diễn từ những bản ghi đã kiểm chứng nào?**

---

## 18. THAM KHẢO KỸ THUẬT CHÍNH THỨC

Các liên kết này dành cho Codex tra cứu API tương ứng; khi triển khai phải kiểm tra tài liệu đúng phiên bản cài đặt.

- spaCy rule-based Matcher: https://spacy.io/api/matcher
- spaCy DependencyMatcher: https://spacy.io/api/dependencymatcher
- spaCy usage: https://spacy.io/usage
- MediaWiki Action API etiquette (User-Agent, serial requests, maxlag): https://www.mediawiki.org/wiki/API:Etiquette
- MediaWiki parsing wikitext: https://www.mediawiki.org/wiki/API:Parsing_wikitext
- Wikidata P54 — member of sports team: https://www.wikidata.org/wiki/Property:P54
- Wikidata P6087 — coach of sports team: https://www.wikidata.org/wiki/Property:P6087
- Neo4j Cypher constraints: https://neo4j.com/docs/cypher-manual/current/schema/constraints/
- Neo4j Graph Data Science: https://neo4j.com/docs/graph-data-science/current/introduction/
- GDS Louvain: https://neo4j.com/docs/graph-data-science/current/algorithms/louvain/
- GDS Betweenness: https://neo4j.com/docs/graph-data-science/current/algorithms/betweenness-centrality/
- GDS Topological link prediction: https://neo4j.com/docs/graph-data-science/current/algorithms/linkprediction/

---

## 19. PROMPT MẪU ĐỂ DÁN CHO CODEX

> Hãy đọc toàn bộ file `PROJECT_PLAN.md` trong repo này. Triển khai dự án theo đúng đặc tả, **tuyệt đối không dùng LLM để trích xuất quan hệ**, chỉ dùng spaCy NER/Matcher/DependencyMatcher, quy tắc xử lý Infobox và suy diễn thời gian có bằng chứng. Khởi tạo repository, environment, cấu hình, Pydantic schemas, fixtures và tests trước. Sau đó làm pipeline Wikipedia crawl → preprocessing → entity linking → relation candidates → validation → exported graph → Neo4j → statistics. Làm tuần tự theo milestone M0–M5, ghi tiến độ và output thực trong `docs/planning/PROGRESS.md`. Không bịa dữ liệu để đạt KPI. Nếu không truy cập Internet/Neo4j, vẫn hoàn thành offline fixture pipeline và hướng dẫn chạy production, đồng thời ghi rõ phần chưa được kiểm thử. Khi mỗi bước hoàn tất, chạy tests, sửa lỗi, rồi chuyển bước. Kết thúc tạo README với đầy đủ lệnh chạy và bảng tình trạng nghiệm thu.
