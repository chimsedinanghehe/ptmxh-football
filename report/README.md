# Báo cáo LaTeX

File chính: `main.tex`.

Trước khi nộp, sửa các macro ở đầu file:

- `\University`, `\Faculty`, `\CourseName`, `\Instructor`, `\GroupName`;
- `\MemberOne` đến `\MemberFour` và bảng phân công nếu số thành viên khác bốn.

Link GitHub đã được lấy từ remote của repository:

`https://github.com/chimsedinanghehe/ptmxh-football`

Biên dịch khuyến nghị bằng XeLaTeX để hiển thị tiếng Việt và Times New Roman:

```powershell
cd report
xelatex main.tex
xelatex main.tex
```

Hoặc dùng `latexmk`:

```powershell
latexmk -xelatex main.tex
```

Tài liệu tham chiếu hai hình trong `../outputs/plots`. Cần giữ cấu trúc thư mục hiện tại khi
biên dịch. Máy phát triển tại thời điểm tạo báo cáo chưa cài TeX distribution, vì vậy chưa có
PDF được sinh cục bộ.
