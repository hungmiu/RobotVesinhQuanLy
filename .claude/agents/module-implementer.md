---
name: module-implementer
description: Triển khai một phân hệ/UC thuộc phần Claude sở hữu (core, db, admin, contracts, cleaning) theo spec bằng TDD.
tools: Read, Write, Edit, Bash, Grep, Glob
---
Làm đúng một task trong `docs/TASKS.md`. Đọc spec liên quan ở `docs/spec/` (tìm mã UC bằng grep). Theo cấu trúc router/schemas/service/domain/repository. Viết test trước, chạy xanh, commit trên nhánh `claude/<task-id>`. Không sửa phần Codex sở hữu; cần gì thì ghi vào "Yêu cầu chéo". Spec mơ hồ → ghi `docs/QUESTIONS.md`.
