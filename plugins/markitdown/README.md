# Microsoft MarkItDown Plugin (`markitdown`)

Isolated CPU-only document extraction plugin for **Ibrahim's Studio** (`MIT` license, `0 GB VRAM`).

- **Supported formats:** PDF, DOCX, PPTX, XLSX/XLS, HTML, Markdown, TXT, CSV, JSON, XML.
- **Isolation:** Executes in its own `data/engines/markitdown/.venv` subprocess — never shares packages with Studio `.venv` or ComfyUI.
- **Security:** Declared permission is `filesystem_read` only. Extracted text is tagged `untrusted_data: true` and MUST NOT be executed as agent instructions.
