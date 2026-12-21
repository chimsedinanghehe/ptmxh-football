# Nội dung slide: Football Knowledge Graph

Mỗi slide gồm 4 phần:
- **Nội dung:** chép lên slide.
- **Hình:** gợi ý minh họa.
- **Lời nói:** lời thoại khi trình bày, không đưa lên slide.
- **Thời gian:** thời lượng gợi ý.

Tổng: 20 phút trình bày (24 slide), 5 phút demo, 5 phút hỏi đáp. Nếu thiếu giờ, bỏ các slide đánh dấu *(có thể bỏ)*.

| Phần | Slide | Điểm | Thời gian |
|---|---|---|---|
| Mở đầu | 1–3 | n/a | 2 phút |
| Làm giàu dữ liệu và đánh giá đồ thị | 4–11 | 2,0 | 6 phút |
| Phân tích mạng xã hội | 12–15 | 1,5 | 3 phút 30 |
| Ứng dụng GraphRAG multi-hop | 16–22 | 4,5 | 7 phút |
| Kết luận | 23–24 | n/a | 1 phút 30 |

---

## Ghi chú cho nhóm (không đưa lên slide)

1. **Hai bộ số liệu.** Slide 3 và slide 12–15 dùng kết quả batch nhóm đã chạy (25.682 cạnh, Leiden 157 cộng đồng, σ = 2,90). Còn top 10 PageRank (slide 14), trang Insight cầu thủ (slide 22) và các ví dụ chatbot lấy từ snapshot app đang chạy, `d7d8298d90a2e8a7` (3.451 node, 25.367 cạnh, 11.363 evidence, 151 cộng đồng, Q = 0,566). Nếu thầy hỏi vì sao số trên hai bộ lệch nhau, câu trả lời là chúng thuộc hai phiên bản snapshot khác nhau.
2. **Audit ngữ nghĩa** (slide 9–10) chạy trên snapshot `2fa6c9e36b8c5147` (27.992 cạnh). Khi trình bày phải nói rõ điều này.
3. **Model LLM:** máy demo đang chạy `qwen3.5:4b` qua Ollama, và mọi số đánh giá chatbot đều đo trên model này. Nếu muốn ghi Gemma 3 4B thì phải đo lại.
4. **Global Search** (GlobalQueryPlan, các intent đã đăng ký) mới có trên nhánh `sasha`, chưa có trên `main`. Phải merge trước khi demo, nếu không thì bỏ các câu Global Search khỏi slide 17 và khỏi kịch bản demo.
5. **Test:** nhánh `tests` có 303 test offline đạt. 211 test bị bỏ qua vì cần Ollama, Neo4j hoặc trang raw.

---

## Slide 1: Trang bìa

**Nội dung**

> **Football Knowledge Graph**
> Phân tích mạng xã hội bóng đá kết hợp GraphRAG và chatbot multi-hop
>
> Học phần: … · Giảng viên: … · Nhóm: … · Lớp: … · Ngày: …

**Hình:** nền tối, góc phải là ảnh một cộng đồng chụp từ trang Cộng đồng.

**Lời nói:** "Em xin trình bày đề tài Football Knowledge Graph. Nhóm em xây dựng một mạng xã hội bóng đá từ Wikipedia, phân tích cấu trúc mạng, rồi dùng nó làm nền cho một chatbot trả lời được những câu hỏi phải nối nhiều quan hệ."

**Thời gian:** 20 giây

---

## Slide 2: Bài toán và mục tiêu

**Nội dung**

**Bài toán**
- Thông tin bóng đá nằm rải rác trên hàng nghìn trang Wikipedia, chủ yếu ở dạng văn bản và bảng
- Câu hỏi kiểu *"Cầu thủ nào từng chơi cho cả Barcelona và PSG?"* phải nối nhiều quan hệ, tìm kiếm từ khóa không trả lời được
- LLM tự trả lời thì dễ bịa nếu không có bằng chứng

**Mục tiêu**
1. Làm giàu đồ thị từ văn bản: thực thể, quan hệ, evidence
2. Đánh giá chất lượng đồ thị đã xây
3. Phân tích mạng: small-world, PageRank, cộng đồng và hạt nhân
4. Chatbot GraphRAG multi-hop dùng LLM ≤ 9B, mọi câu trả lời có trích dẫn

**Hình:** bên trái là một đoạn văn Wikipedia, mũi tên ở giữa, bên phải là đồ thị nhỏ gồm vài node.

**Lời nói:** "Dữ liệu có sẵn nhưng ở dạng văn bản. Muốn trả lời câu hỏi về quan hệ thì phải biến văn bản thành đồ thị. Bốn mục tiêu trên slide tương ứng với bốn phần em sẽ trình bày."

**Thời gian:** 50 giây

---

## Slide 3: Kết quả tổng quan

**Nội dung**

| Thành phần | Kết quả |
|---|---|
| Trang Wikipedia đã thu thập | 4.207 |
| Node (Person, Club) | 3.540 |
| Cạnh accepted, 12 loại quan hệ | 25.682 |
| Evidence (câu nguồn) | 8.016 |
| Cộng đồng Leiden / Modularity | 157 / 0,5935 |
| Small-world σ / Đường kính | 2,90 / 10 |
| LLM | qwen3.5:4b (≈ 4 tỷ tham số) |
| Kiểm thử | 303 test offline đạt |

**Hoàn thành toàn bộ chuỗi: thu thập → trích xuất → đánh giá → phân tích mạng → Neo4j → chatbot → giao diện web.**

**Hình:** bảng bên trái; bên phải là biểu đồ cột số cạnh theo loại quan hệ.

**Lời nói:** "Đây là kết quả tổng quan. Có hai con số em muốn thầy chú ý: σ bằng 2,9, nghĩa là mạng có tính thế giới nhỏ, và modularity 0,59, nghĩa là cộng đồng tách bạch rõ. Em sẽ giải thích cả hai ở phần phân tích."

**Thời gian:** 50 giây

---

# PHẦN 1: LÀM GIÀU DỮ LIỆU (2 điểm)

## Slide 4: Nguồn dữ liệu và pipeline

**Nội dung**

**Nguồn**
- **Wikipedia tiếng Anh:** văn bản, infobox, bảng đội hình theo mùa, liên kết nội bộ
- **Wikidata API:** ID chuẩn, phân loại thực thể, phân biệt thực thể trùng tên

**Pipeline**

Seed → Crawler → Tiền xử lý → Nhận dạng thực thể → Entity linking → Trích xuất quan hệ → Quality gates → Accepted snapshot → Neo4j + Analytics + GraphRAG

**Thiết kế**
- Crawler gọi MediaWiki API, cache theo revision, có checkpoint/resume; frontier mở rộng tự động từ seed qua liên kết
- Dữ liệu chia 3 tầng: raw → interim → processed
- Snapshot bất biến: có `snapshot_id` và hash nội dung; API và chatbot chỉ đọc snapshot accepted

**Hình:** sơ đồ các ô nối mũi tên, tô màu theo 3 nhóm: thu thập, xử lý, sử dụng.

**Lời nói:** "Pipeline đi từ một tập seed rồi mở rộng dần qua liên kết. Mỗi lần dựng đồ thị, hệ thống sinh một snapshot có mã định danh và hash nội dung, nhờ đó mọi con số trong báo cáo đều truy ngược được về một phiên bản dữ liệu cụ thể."

**Thời gian:** 50 giây

---

## Slide 5: Nhận dạng thực thể (node)

**Nội dung**

**Loại node**
- **Person:** Player, Coach, Agent (một người có thể giữ nhiều vai trò)
- **Club:** đội một; đội trẻ/dự bị nếu xác định được (`team_level`)

**Kỹ thuật**
- Phân tích tiêu đề, infobox, liên kết nội bộ
- Từ điển alias; chuẩn hóa tên và Unicode
- Liên kết Wikidata để gán ID chuẩn
- Phân giải tên trùng: "Ronaldo" → Cristiano Ronaldo hay Ronaldo Nazário. Khi không chắc, chatbot hỏi lại người dùng

**Làm giàu thuộc tính từ infobox**
- Cầu thủ: ngày sinh, chiều cao, vị trí, quốc tịch
- CLB: thông tin cơ bản của câu lạc bộ
- Mỗi thuộc tính lưu kèm revision của trang nguồn, nên chatbot trích dẫn được ("Messi cao bao nhiêu?")

**Hình:** chụp trang Khám phá thực thể của một cầu thủ, khoanh đỏ khung profile.

**Lời nói:** "Thử thách lớn nhất của bước này là tên trùng. 'Ronaldo' có thể là hai người khác nhau. Hệ thống dùng Wikidata ID làm khóa chuẩn. Khi người dùng gõ một tên mơ hồ, chatbot không đoán mà hỏi lại."

**Thời gian:** 50 giây

---

## Slide 6: Nhận dạng quan hệ (cạnh)

**Nội dung**

**12 loại quan hệ**

| Nhóm | Quan hệ |
|---|---|
| Sự nghiệp | PLAYED_FOR · LOANED_TO · TRANSFERRED_TO · MANAGED_CLUB |
| Suy diễn xã hội | TEAMMATE_OF · COACHED_PLAYER |
| Quan hệ HLV | ASSISTANT_TO · TACTICALLY_INFLUENCED_BY |
| Người đại diện | REPRESENTED_BY · BROKERED_TRANSFER |
| Xung đột | CONFLICTED_WITH · LEFT_CLUB_DUE_TO_CONFLICT |

**3 cách trích xuất**
1. **Dữ liệu cấu trúc:** infobox (senior career, managerial career), bảng đội hình trang CLB
2. **Luật ngôn ngữ:** spaCy Matcher, PhraseMatcher, DependencyMatcher; kiểm tra vai trò, ngữ cảnh, chiều câu; loại câu phủ định, giả định, tin đồn
3. **Suy diễn thời gian:**
   - TEAMMATE_OF: hai cầu thủ cùng đội một trong giai đoạn chồng nhau
   - COACHED_PLAYER: giai đoạn HLV dẫn dắt giao với giai đoạn cầu thủ ở CLB

**Evidence của mỗi cạnh:** câu nguồn, URL, page ID, revision, section, thời điểm thu thập

**Hình:** một câu ví dụ tô màu, kèm cạnh sinh ra:
> "In 2009, he **joined** *Real Madrid* **on loan** from …" → `Person —LOANED_TO→ Real Madrid`

**Lời nói:** "Mỗi cách trích xuất có ưu nhược điểm riêng. Infobox gần như luôn đúng nhưng chỉ có thông tin sự nghiệp. Luật văn bản lấy được quan hệ hiếm như mâu thuẫn hay ảnh hưởng chiến thuật nhưng dễ sai hơn. Suy diễn thời gian sinh ra hai quan hệ xã hội: đồng đội và thầy trò. Đó là những cạnh làm cho đồ thị thành một mạng xã hội thật sự."

**Thời gian:** 1 phút

---

## Slide 7: Đánh giá đồ thị: 4 lớp

**Nội dung**

| Lớp | Câu hỏi được trả lời | Phạm vi | Trạng thái |
|---|---|---|---|
| 1. Quality gates khi trích xuất | Cạnh có đủ tín hiệu để được chấp nhận không? | Mọi ứng viên | Đã chạy |
| 2. Kiểm tra cấu trúc tự động | Đồ thị có đúng schema không? | Toàn bộ đồ thị | Đã chạy |
| 3. Audit ngữ nghĩa (LLM-as-judge) | Evidence có thật sự chứng minh cạnh không? | 100% cạnh accepted | Đã chạy |
| 4. Gold set do người gán nhãn | Precision/recall thật là bao nhiêu? | Mẫu phân tầng | Có pipeline, đang gán nhãn |

**Hình:** 4 tầng xếp chồng như cái phễu, càng xuống càng chặt.

**Lời nói:** "Nhóm em đánh giá đồ thị theo bốn lớp, mỗi lớp bắt một loại lỗi khác nhau. Lớp 1 và 2 bảo đảm đồ thị đúng hình thức. Lớp 3 kiểm tra từng cạnh có đúng nghĩa không, trên toàn bộ đồ thị. Lớp 4 là chuẩn vàng do người gán nhãn để công bố precision và recall."

**Thời gian:** 40 giây

---



## Slide 9: Lớp 3: audit ngữ nghĩa toàn bộ cạnh

**Nội dung**

**Cách làm**
- Chấm toàn bộ **27.992 cạnh accepted** (snapshot `2fa6c9e3`)
- Giám khảo (gpt-4o-mini) nhận: định nghĩa 12 quan hệ, câu evidence, URL, section; với cạnh suy diễn thì nhận thêm các bản ghi gốc
- Mỗi cạnh nhận nhãn **Correct / Incorrect / Uncertain**, kèm loại lỗi
- Quy tắc chặt: evidence chỉ ngắn hoặc mơ hồ thì gán **Uncertain**, không được gán Incorrect

**Kết quả**

| Nhãn | Số cạnh | Tỷ lệ |
|---|---:|---:|
| Correct | 18.973 | 67,8% |
| Incorrect | 1.451 | 5,2% |
| Uncertain | 7.568 | 27,0% |

- **Precision trên các cạnh đã có kết luận:** 18.973 / 20.424 = **92,9%**
- **Precision chặt** (tính Uncertain là sai): **67,8%**

**Lỗi theo loại (1.451 cạnh sai)**

| Loại lỗi | Số cạnh |
|---|---:|
| Sai thời gian (suy diễn đồng đội/thầy trò khi năm không giao nhau) | 573 |
| Ngữ cảnh sai (tin đồn, lời đề nghị bị từ chối…) | 323 |
| Sai thực thể | 308 |
| Sai vai trò (cho mượn bị nhận nhầm là chuyển nhượng…) | 246 |

**Hình:** donut 3 nhãn, cạnh đó là cột ngang 4 loại lỗi.

**Lời nói:** "Lớp ba là audit ngữ nghĩa trên toàn bộ gần 28 nghìn cạnh. Bọn em dùng LLM làm giám khảo, với quy tắc chặt: thiếu thông tin thì phải gán Uncertain chứ không được gán sai. Nếu chỉ tính các cạnh đã có kết luận thì precision là 92,9%. Bọn em cũng báo cả con số chặt 67,8% để thầy thấy cận dưới. Giám khảo là công cụ đánh giá, không nằm trong ứng dụng; ứng dụng vẫn dùng model 4 tỷ tham số."

**Thời gian:** 1 phút

---

## Slide 10: Lớp 3 (tiếp): lỗi đến từ đâu và đã xử lý ra sao

**Nội dung**

**Theo cách trích xuất**

| Cách trích xuất | Cạnh | Tỷ lệ sai | Precision (bỏ Uncertain) |
|---|---:|---:|---:|
| Infobox | 12.790 | 0,8% | **98,9%** |
| Suy diễn thời gian | 7.513 | 7,2% | 87,3% |
| spaCy matcher | 5.932 | 10,8% | 87,8% |
| Bảng đội hình trang CLB | 1.724 | 9,7% | 86,1% |

**Theo loại quan hệ (tỷ lệ sai)**

| Quan hệ | Tổng | Sai |
|---|---:|---:|
| TRANSFERRED_TO | 2.451 | 9,4% |
| TEAMMATE_OF | 6.628 | 7,9% |
| LOANED_TO | 4.335 | 4,8% |
| PLAYED_FOR | 9.567 | 4,1% |
| MANAGED_CLUB | 3.757 | 1,9% |
| COACHED_PLAYER | 885 | 2,2% |

**Luật gây lỗi nhiều nhất:** `played_for_v1` (22,4% sai) · `joined_on_loan_v1` (10,3%) · `club_current_player_v1` (9,9%)

**Hành động**
1. Loại 1.451 cạnh Incorrect, sinh snapshot mới 26.541 cạnh
2. Dùng thống kê theo luật để biết luật nào cần siết lại

**Hình:** cột ngang tỷ lệ sai theo cách trích xuất; infobox nổi bật là nguồn tin cậy nhất.

**Lời nói:** "Audit không chỉ cho ra một con số mà còn cho biết lỗi nằm ở đâu. Dữ liệu cấu trúc gần như không sai, 98,9%. Lỗi tập trung ở luật văn bản và ở suy diễn đồng đội khi năm thi đấu ghi không chính xác. Bọn em đã loại các cạnh sai và dùng bảng theo luật để biết cần sửa luật nào trước."

**Thời gian:** 50 giây



# PHẦN 2: PHÂN TÍCH MẠNG XÃ HỘI (1,5 điểm)

## Slide 12: Biểu diễn đồ thị cho phân tích *(có thể gộp vào slide 13)*

**Nội dung**

| Knowledge graph gốc | Projection để phân tích |
|---|---|
| Có hướng, 12 loại cạnh | Vô hướng, không trọng số |
| Có thời gian và evidence | Gộp cạnh song song, loại self-loop |
| Nhiều quan hệ giữa cùng một cặp node | 3.540 node, 20.678 cạnh |

**Neo4j lưu:** Entity, Evidence, GraphSnapshot, các quan hệ theo ontology. Mỗi node mang thêm degree, PageRank, core number, community.

**Lời nói:** "Đồ thị tri thức gốc có hướng và nhiều loại cạnh. Để chạy các thuật toán mạng xã hội, bọn em chiếu nó thành đồ thị vô hướng: hai người có quan hệ bất kỳ thì nối một cạnh."

**Thời gian:** 30 giây

---

## Slide 13: Chứng minh small-world

**Nội dung**

**Thành phần liên thông lớn nhất:** 3.392 node, 20.670 cạnh

| Chỉ số | Mạng thật | Mạng đối chứng |
|---|---:|---:|
| Khoảng cách trung bình L | 3,772 | 3,307 |
| Hệ số phân cụm C | 0,0993 | 0,0300 |
| Đường kính D | 10 | n/a |

**σ = (C / C₀) / (L / L₀) = (0,0993 / 0,0300) / (3,772 / 3,307) = 2,90 > 1 → mạng có tính small-world**

- **Mạng đối chứng:** trung bình của 100 đồ thị ngẫu nhiên tạo bằng connected double-edge swap, giữ nguyên degree từng node, số node, số cạnh và tính liên thông
- **Diễn giải:** trung bình chưa tới 4 bước là nối được hai người bất kỳ; độ phân cụm gấp khoảng 3,3 lần mạng ngẫu nhiên

**Hình:** histogram độ dài đường đi ngắn nhất (đỉnh ở 3–4), kèm bảng so sánh.

**Lời nói:** "Định nghĩa small-world có hai vế: khoảng cách ngắn như mạng ngẫu nhiên, nhưng phân cụm cao hơn hẳn. L của mạng thật là 3,77, gần với 3,31 của mạng đối chứng, trong khi C cao gấp 3,3 lần. Bọn em chọn mạng đối chứng giữ nguyên degree vì mạng bóng đá có những CLB lớn làm hub. So với đồ thị ngẫu nhiên Erdős–Rényi thì σ sẽ bị thổi phồng tới vài chục."

**Thời gian:** 1 phút

---

## Slide 14: PageRank và xếp hạng node

**Nội dung**

**Cấu hình:** alpha = 0,85 · power iteration · tolerance 10⁻⁸ · tối đa 200 vòng lặp

**Top 10 theo PageRank** (snapshot `d7d8298d`)

| # | Cầu thủ / HLV | PageRank | Degree | | CLB | PageRank | Degree |
|---|---|---:|---:|---|---|---:|---:|
| 1 | Pep Guardiola | 0,00126 | 59 | | Chelsea | 0,00419 | 158 |
| 2 | Craig Dawson | 0,00124 | 79 | | West Ham United | 0,00404 | 140 |
| 3 | Mason Holgate | 0,00121 | 66 | | Manchester United | 0,00383 | 140 |
| 4 | Salomón Rondón | 0,00114 | 62 | | Nottingham Forest | 0,00351 | 137 |
| 5 | Dara O'Shea | 0,00105 | 60 | | Arsenal | 0,00350 | 117 |
| 6 | Alex Palmer | 0,00101 | 62 | | Sunderland | 0,00345 | 128 |
| 7 | Pablo Sarabia | 0,00098 | 54 | | Manchester City | 0,00344 | 135 |
| 8 | David Button | 0,00097 | 52 | | Aston Villa | 0,00338 | 127 |
| 9 | Sam Johnstone | 0,00096 | 57 | | Watford | 0,00336 | 118 |
| 10 | Nathan Aké | 0,00093 | 52 | | Liverpool | 0,00335 | 115 |

**Nhận xét**
- Pep Guardiola đứng đầu dù degree chỉ 59, thấp hơn Craig Dawson (79): ông nối tới những CLB và cầu thủ có PageRank cao (Barcelona, Bayern, Man City)
- Top cầu thủ là những người khoác áo nhiều CLB Anh: chơi cho nhiều đội thì kết nối tới nhiều nhóm đồng đội
- CLB: Premier League chiếm toàn bộ top 10, phản ánh độ phủ dữ liệu (seed tập trung vào bóng đá Anh)

**Ứng dụng:** xếp hạng trong trang Khám phá thực thể; kết hợp với hạt nhân cộng đồng trong Global Search.

**Hình:** hai cột ngang top 10, tô màu theo loại node.

**Lời nói:** "Điểm đáng chú ý là Pep Guardiola đứng đầu dù số kết nối ít hơn nhiều cầu thủ khác. PageRank không đếm số bạn bè mà đo bạn bè của mình quan trọng đến đâu. Pep nối tới các CLB lớn và các cầu thủ hàng đầu. Còn việc top 10 CLB toàn là đội Anh là thiên lệch của dữ liệu, bọn em ghi nhận ở phần hạn chế."

**Thời gian:** 1 phút

---

## Slide 15: Cộng đồng Leiden và hạt nhân k-core

**Nội dung**

**Thuật toán:** Leiden · resolution 1,0 · seed 42 · đồ thị vô hướng không trọng số

**Kết quả:** **157 cộng đồng** · modularity **0,5935** (trên 0,3 được coi là cấu trúc cộng đồng rõ)

**Tìm hạt nhân**
- Chạy k-core trên đồ thị con của từng cộng đồng
- Node có core number bằng max core là hạt nhân
- Ví dụ community:0016: 84 node, 1.418 cạnh, max core 40, **41 node hạt nhân**

**Lưu ý:** 139 cộng đồng chỉ có 1 node (node cô lập); khi phân tích, hệ thống lọc theo quy mô.

**Hình:** chụp trang Cộng đồng, bên trái là toàn cộng đồng, bên phải là chế độ chỉ hiện hạt nhân.

**Lời nói:** "Leiden chia mạng thành 157 cộng đồng với modularity 0,59, cấu trúc cộng đồng rất rõ. Trong mỗi cộng đồng, bọn em tìm hạt nhân bằng k-core: tập node mà mỗi node nối với ít nhất k node khác trong tập. Ví dụ cộng đồng 16 có 41 node, mỗi node nối với ít nhất 40 node còn lại, tức là gần như một đội hình thi đấu cùng nhau nhiều mùa."

**Thời gian:** 1 phút

---

# PHẦN 3: ỨNG DỤNG CHATBOT GRAPHRAG MULTI-HOP (4,5 điểm)

## Slide 16: Mô hình ngôn ngữ nhỏ ≤ 9B

**Nội dung**

**Model: qwen3.5:4b chạy local qua Ollama**
- Khoảng 4 tỷ tham số, đáp ứng yêu cầu ≤ 9B
- Chạy trên máy cá nhân: không tốn phí API, dữ liệu không rời máy
- Hỗ trợ tiếng Việt; hỗ trợ structured output (constrained decoding theo JSON schema)
- API tương thích OpenAI: đổi sang OpenRouter hoặc provider khác chỉ cần sửa cấu hình

**LLM đóng 2 vai trò**
1. **Planner:** hiểu câu hỏi và trả về một truy vấn có kiểu (QuerySpec)
2. **Writer:** diễn đạt kết quả lấy từ graph thành câu trả lời có trích dẫn

**LLM không làm:** tự viết Cypher · tự tạo số liệu · trích xuất quan hệ cho đồ thị

**Hình:** hai ô Planner và Writer kẹp giữa là khối Neo4j.

**Lời nói:** "Bọn em chọn một model 4 tỷ tham số chạy local. Model nhỏ thì dễ bịa, nên bọn em không cho nó làm những việc cần chính xác. Nó chỉ làm hai việc: hiểu câu hỏi thành một truy vấn có cấu trúc, và viết lại kết quả thành câu văn. Phần tính toán hoàn toàn do Neo4j làm."

**Thời gian:** 50 giây

---

## Slide 17: Kiến trúc GraphRAG

**Nội dung**

```
Câu hỏi + lịch sử hội thoại
  │
  ├─ Đường tắt bằng luật (các mẫu câu cố định)
  ▼
LLM planner → QuerySpec có kiểu
  (JSON schema sinh từ Pydantic + constrained decoding:
   model không thể trả quan hệ hay phép toán ngoài danh sách)
  ▼
Bind: phân giải thực thể · hỏi lại khi tên mơ hồ · chặn việc đổi nhầm quan hệ thành degree
  ▼
Handler: Relations · Find · Path · Aggregate · Metric · Profile · GraphStats · Global Search
  ▼
Cypher viết sẵn chạy trên Neo4j (chỉ đọc active snapshot)
  ▼
LLM writer → kiểm tra grounding → câu trả lời + nguồn
```

**Hai kiểu truy vấn**
- **Local Search** (một hoặc vài thực thể): "Rivaldo từng chơi cho những CLB nào?", "Messi và Barcelona có quan hệ gì?"
- **Global Search** (toàn mạng): "Cộng đồng nào có mật độ cao nhất?", "CLB nào nhận nhiều chuyển nhượng nhất?", "Node nào vừa PageRank cao vừa thuộc hạt nhân?"

**Hình:** sơ đồ khối của luồng trên; ô Neo4j tô đậm.

**Lời nói:** "Điểm mấu chốt của kiến trúc là LLM không viết Cypher. Nó trả về một object có kiểu, và schema của object này được ép ngay lúc sinh token, nên model không thể bịa ra một quan hệ không tồn tại. Code kiểm tra object rồi gọi đúng câu Cypher đã viết sẵn. Nhờ vậy model 4B vẫn trả lời được câu hỏi khó mà không phải tự sinh truy vấn."

**Thời gian:** 1 phút 10

---

## Slide 18: Suy luận multi-hop: ví dụ thật

**Nội dung**

**Ví dụ 1: giao hai điều kiện (2 bước)**
*"Cầu thủ nào từng chơi cho cả Barcelona và PSG?"*
```json
{"op": "find", "node_type": "Person",
 "conditions": [{"relation": "played_for", "target": "FC Barcelona"},
                {"relation": "played_for", "target": "Paris Saint-Germain"}]}
```
Barcelona ← PLAYED_FOR ← **Người** → PLAYED_FOR → PSG
→ **Lionel Messi, Neymar, Zlatan Ibrahimović**, mỗi người kèm nguồn cho từng cạnh

**Ví dụ 2: quan hệ được suy diễn từ hai cạnh**
*"Ai từng huấn luyện Haaland?"* → `{"op": "relations", "entities": ["Erling Haaland"], "relation": "coached"}`
- Haaland → PLAYED_FOR → Man City ← MANAGED_CLUB ← HLV, với giai đoạn giao nhau
- → **Pep Guardiola (2022/23–2024/25), Enzo Maresca (2022/23)**

**Ví dụ 3: tìm đường đi (tối đa 4 bước)**
*"Messi và Haaland liên quan thế nào?"* → `{"op": "path", "entities": ["Lionel Messi", "Erling Haaland"]}`
- Messi → PLAYED_FOR → Barcelona C (2003–04) ← PLAYED_FOR ← Pep Guardiola (1988–89) → COACHED_PLAYER → Haaland

**Ràng buộc chung:** giữ nguyên hướng cạnh · chỉ dùng cạnh có evidence · hiển thị reasoning path

**Hình:** chụp chatbot trả lời ví dụ 1, cạnh đó là trang Đường đi hiển thị ví dụ 3.

**Lời nói:** "Ba ví dụ này là ba kiểu multi-hop. Ví dụ một giao hai quan hệ lúc truy vấn. Ví dụ hai là quan hệ thầy trò đã được suy diễn từ hai cạnh ngay lúc xây đồ thị, có kiểm tra thời gian. Ví dụ ba là tìm đường đi. Đường đi này cho thấy Messi và Pep cùng từng chơi cho đội Barcelona C, nhưng cách nhau 15 năm. Đồ thị nối được hai người, nhưng phải đọc mốc thời gian trên từng cạnh mới hiểu đúng ý nghĩa của đường đi."

**Thời gian:** 1 phút 20

---

## Slide 19: Chống bịa (grounding)

**Nội dung**

| Tình huống | Cách xử lý |
|---|---|
| Câu trả lời có số liệu | Mọi con số phải có trong dữ liệu truy xuất; nếu không thì bắt LLM viết lại một lần |
| Mọi khẳng định | Trích dẫn nguồn [1], [2] trỏ tới cạnh và evidence trong snapshot |
| Tên mơ hồ ("Ronaldo") | Hỏi lại người dùng muốn nói tới ai |
| Câu ngoài phạm vi ("Thời tiết Hà Nội?") | Từ chối |
| Đồ thị không lưu thông tin ("Rooney ghi bao nhiêu bàn?") | Nói rõ không có dữ liệu thay vì đoán |
| Câu hỏi nối tiếp ("Anh ấy còn chơi cho ai?") | Giữ thực thể và tiêu chí của lượt trước |

**Hình:** 2 ảnh chụp: chatbot hỏi lại "Ronaldo"; chatbot từ chối câu ngoài phạm vi.

**Lời nói:** "Với model nhỏ, việc chống bịa phải nằm trong code chứ không chỉ trong prompt. Ví dụ, sau khi model viết xong, hệ thống so từng con số trong câu trả lời với dữ liệu đã truy xuất. Thấy số lạ thì bắt viết lại."

**Thời gian:** 50 giây

---

## Slide 20: Đánh giá chatbot

**Nội dung**

**Tầng hiểu câu hỏi** (intent + thực thể, model `qwen3.5:4b`)

| Tập | Số câu | Đúng |
|---|---:|---:|
| Dev | 498 | 71% (75% trên các câu đã chắc nhãn) |
| Holdout (không dùng khi phát triển) | 72 | **85%** |

**Trước và sau khi chuyển sang LLM-first** (tập dev)

| Cách làm | Đúng |
|---|---:|
| Chỉ dùng luật | 33% |
| Luật + LLM phân loại | 68% |
| LLM planner + truy vấn có kiểu | 71% (75% trên các câu đã chắc nhãn) |

**Theo kiểu câu (dev)**

| Kiểu | Đúng | Kiểu | Đúng |
|---|---:|---|---:|
| Câu chuẩn | 100% | Không dấu | 73% |
| Đồng nghĩa | 89% | Câu ngắn | 79% |
| Có mốc thời gian | 88% | Hội thoại nhiều lượt | 69% |
| Tiếng Anh | 83% | Có lỗi gõ | 69% |
| Diễn đạt lạ | 84% | Biệt danh | 19% |

**Kiểm thử đầu-cuối:** 95/100 câu hỏi đơn · 76/101 kịch bản hội thoại

**Hình:** cột 33% → 68% → 75%, cạnh đó là bảng theo kiểu câu.

**Lời nói:** "Bọn em xây một bộ gần 500 câu với nhiều kiểu diễn đạt, và một tập holdout 72 câu không dùng trong lúc phát triển để tránh học thuộc. Chuyển từ luật sang LLM-first nâng độ chính xác từ 33% lên 75%; trên holdout đạt 85%. Điểm yếu rõ nhất là biệt danh như 'CR7' hay 'La Pulga', chỉ 19%. Đó là hướng phát triển tiếp theo."

**Thời gian:** 1 phút

---

## Slide 21: Giao diện web

**Nội dung**

| Trang | Chức năng |
|---|---|
| **Tổng quan** | Số node, cạnh, phân bố quan hệ, chỉ số mạng |
| **Khám phá thực thể** | Profile từ infobox, degree / PageRank / core / cộng đồng, đồ thị lân cận, evidence |
| **Cộng đồng** | Danh sách cộng đồng, đồ thị con, chế độ chỉ hiện hạt nhân, báo cáo cộng đồng |
| **Insight cầu thủ** | Phân tích sự nghiệp: CLB chia sẻ cầu thủ, tuổi khi gia nhập (slide 22) |
| **Đường đi** | Multi-hop giữa hai node, chọn loại quan hệ, loại trừ node |
| **Hỏi đáp AI** | Chatbot GraphRAG, có reasoning path và nguồn |

**Hình:** lưới 2×3 ảnh chụp 6 trang.

**Lời nói:** "Giao diện có sáu trang. Phần demo sau đây em sẽ đi qua bốn trang chính."

**Thời gian:** 30 giây

---

## Slide 22: Insight cầu thủ: phân tích từ sự nghiệp

**Nội dung**

*Chỉ dùng cạnh từ dữ liệu cấu trúc (infobox, bảng đội hình), là nguồn có precision 98,9%.*

**CLB nào chia sẻ nhiều cầu thủ nhất?** (tính cả cho mượn)

| Cặp CLB | Cầu thủ chung | Jaccard |
|---|---:|---:|
| Jong Ajax ↔ AFC Ajax | 18 | 0,25 |
| Watford ↔ Udinese | 17 | 0,16 |
| West Brom ↔ Birmingham City | 16 | 0,09 |
| Man United ↔ Aston Villa | 15 | 0,07 |
| FC Liefering ↔ RB Salzburg | 14 | **0,70** |

→ Cặp đội trẻ–đội một (Ajax, Salzburg) và cặp **cùng chủ sở hữu** (Watford–Udinese, cùng thuộc gia đình Pozzo) nổi lên rõ.

**CLB tuyển trẻ hay tuyển già?** (2000–2025, 4.811 lượt gia nhập, trung vị toàn mạng 23 tuổi)

| Tuyển trẻ nhất | Trung vị | | Tuyển già nhất | Trung vị |
|---|---:|---|---|---:|
| Jong Ajax | 18 | | Derby County | 30 |
| Manchester United | 19 | | Burnley | 27 |
| Arsenal | 19 | | Atlético Madrid | 26,5 |
| AS Monaco | 19 | | Fulham | 26,5 |

*Tuổi = năm bắt đầu giai đoạn thi đấu trừ năm sinh trong infobox; không tính cho mượn.*

**Hình:** chụp trang Insight cầu thủ.

**Lời nói:** "Đây là ứng dụng phân tích thứ hai ngoài chatbot. Từ đồ thị, bọn em tìm được những cặp CLB chia sẻ nhiều cầu thủ. Có cặp đúng như dự đoán, như đội trẻ và đội một của Ajax. Nhưng cũng có cặp thú vị như Watford và Udinese: hai CLB cùng một chủ sở hữu nên thường xuyên trao đổi cầu thủ. Đồ thị tự phát hiện ra mối liên hệ đó mà không ai phải nhập tay."

**Thời gian:** 1 phút

---

## Slide 23: Kiến trúc phần mềm *(có thể bỏ)*

**Nội dung**

| Nhóm | Công nghệ |
|---|---|
| Thu thập | MediaWiki API, Wikidata API |
| Xử lý, NLP | Python, spaCy, Pandas, PyArrow |
| Phân tích graph | NetworkX, igraph, leidenalg |
| Lưu trữ | Neo4j, Cypher, snapshot Parquet |
| Backend | FastAPI, Pydantic, Uvicorn |
| Frontend | React, TypeScript, Vite |
| LLM | qwen3.5:4b qua Ollama (tương thích OpenAI API) |
| Vận hành | Docker, PowerShell, Git |

**Kiểm thử:** 303 test offline đạt · bộ eval chatbot 498 + 72 câu · e2e 100 câu và 101 kịch bản

**Thời gian:** 20 giây

---

## Slide 24: Kết luận, hạn chế và hướng phát triển

**Nội dung**

**Kết quả chính**
- Knowledge graph bóng đá: 3.540 node, 25.682 cạnh, 12 loại quan hệ, mọi cạnh có evidence
- Đánh giá 4 lớp; audit toàn bộ cạnh cho precision 92,9% (bỏ Uncertain), riêng infobox 98,9%
- Small-world σ = 2,90; Leiden modularity 0,5935
- Chatbot GraphRAG multi-hop với LLM 4B: holdout 85%, câu trả lời có trích dẫn

**Hạn chế**
- Chỉ dùng Wikipedia, thiên về bóng đá Anh
- 27% cạnh chưa kết luận được đúng hay sai; gold set chưa xong nên chưa có recall
- Còn thiếu cạnh: ví dụ chưa có cạnh Pep huấn luyện Messi (Barcelona 2008–2012)
- Chuyển nhượng chưa có CLB bán và phí chuyển nhượng
- 139 cộng đồng chỉ có một node
- Chatbot yếu với biệt danh và hội thoại nhiều lượt

**Hướng phát triển**
- Hoàn thiện gold set, công bố P/R/F1
- Graph theo thời gian (mùa giải, sự kiện chuyển nhượng)
- Thêm nguồn báo chí; kết hợp vector retrieval (hybrid GraphRAG)
- Từ điển biệt danh, cải thiện ngữ cảnh hội thoại

**Lời nói:** "Tóm lại, nhóm em đã xây dựng được một đồ thị tri thức có kiểm chứng, phân tích nó như một mạng xã hội, và dùng nó làm nền cho một chatbot không bịa. Hạn chế lớn nhất là độ phủ dữ liệu và việc chưa đo được recall. Em xin chuyển sang phần demo."

**Thời gian:** 1 phút

---

## Kịch bản demo 5 phút

| Thời gian | Trang | Thao tác | Điều muốn thầy thấy |
|---|---|---|---|
| 0:00–0:30 | Tổng quan | Lướt các con số | Quy mô đồ thị |
| 0:30–1:30 | Khám phá thực thể | Mở Pep Guardiola: profile, PageRank #1, cộng đồng, đồ thị lân cận, bấm một evidence | Node có chỉ số mạng và nguồn |
| 1:30–2:15 | Cộng đồng | Mở cộng đồng lớn, bật chế độ chỉ hiện hạt nhân | k-core |
| 2:15–2:45 | Insight cầu thủ | Chỉ cặp Watford ↔ Udinese | Phát hiện quan hệ ngầm |
| 2:45–5:00 | Hỏi đáp AI | 4 câu bên dưới | Multi-hop, nguồn, không bịa |

**4 câu hỏi demo**
1. "Cầu thủ nào từng chơi cho cả Barcelona và PSG?" → Messi, Neymar, Ibrahimović kèm nguồn
2. "Ai từng huấn luyện Haaland?" → Pep, Maresca kèm mùa giải
3. "Ronaldo từng chơi cho những CLB nào?" → chatbot hỏi lại → chọn Cristiano → hỏi tiếp "Anh ấy có đồng đội nào ở Real Madrid?"
4. "Thời tiết Hà Nội hôm nay thế nào?" → từ chối

**Chuẩn bị**
- Trước giờ trình bày, chạy `scripts/warm_ollama.py` để model nạp sẵn vào bộ nhớ
- Bật Neo4j, kiểm tra cả 4 câu chạy đúng
- Quay sẵn video dự phòng

---

## Câu hỏi thầy có thể hỏi

| Câu hỏi | Ý trả lời |
|---|---|
| Vì sao đối chứng bằng đồ thị giữ nguyên degree? | Erdős–Rényi bỏ qua hub nên σ bị thổi phồng tới khoảng 26; giữ nguyên degree là so sánh công bằng, cho σ = 2,90 |
| Audit bằng LLM có tin được không? Có trái yêu cầu ≤ 9B không? | Đây là công cụ đánh giá, không nằm trong ứng dụng. Quy tắc chặt: thiếu thông tin thì gán Uncertain. Kết quả sẽ được đối chiếu với gold set do người gán |
| 27% Uncertain là gì? | Phần lớn là cạnh suy diễn, hoặc evidence chỉ là tiêu đề bảng sự nghiệp. Vẫn giữ trong đồ thị; gold set sẽ ước lượng tỷ lệ đúng thật trong nhóm này |
| Vì sao chưa có recall? | Muốn có recall phải gán nhãn đầy đủ mọi quan hệ có trong trang; chấm ứng viên chỉ đo được precision |
| Vì sao Pep đứng đầu PageRank dù degree thấp? | PageRank lan truyền độ quan trọng từ láng giềng; Pep nối tới CLB và cầu thủ có PageRank cao |
| Vì sao top CLB toàn đội Anh? | Seed và frontier tập trung vào bóng đá Anh: đây là thiên lệch dữ liệu, không phải kết luận về bóng đá |
| Pep có huấn luyện Messi không, sao đồ thị không có? | Có, nhưng cạnh COACHED_PLAYER chỉ sinh khi có cả giai đoạn dẫn dắt lẫn giai đoạn thi đấu đã xác nhận. Đây là lỗi bỏ sót (recall), đúng là thứ gold set sẽ đo |
| LLM 4B có bịa không? | Planner bị schema ràng buộc; Cypher viết sẵn; câu trả lời qua kiểm tra số và citation, bịa thì bắt viết lại |
| Multi-hop nằm ở đâu? | Lúc xây đồ thị: suy diễn TEAMMATE_OF, COACHED_PLAYER từ hai cạnh. Lúc truy vấn: Find giao nhiều điều kiện, Path tìm đường tối đa 4 bước |
| Repeated SPO có phải lỗi không? | Không nhất thiết: có thể là các giai đoạn khác nhau (cho mượn hai lần tới cùng CLB) |
| Vì sao chọn Leiden thay vì Louvain? | Leiden bảo đảm mỗi cộng đồng liên thông; Louvain có thể sinh cộng đồng bị đứt rời |
