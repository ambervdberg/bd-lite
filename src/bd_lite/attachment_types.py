"""Allowed attachment types, shared by the server check and the client help."""

MARKDOWN = "text/markdown"
EXTENSIONS = {
    "image/png": ("PNG", (".png",)),
    "image/jpeg": ("JPEG", (".jpg", ".jpeg")),
    "image/webp": ("WebP", (".webp",)),
    "image/gif": ("GIF", (".gif",)),
    "application/pdf": ("PDF", (".pdf",)),
    MARKDOWN: ("UTF-8 Markdown (.md)", (".md",)),
}
_LABELS = [label for label, _ in EXTENSIONS.values()]
ALLOWED_TYPES = f"{', '.join(_LABELS[:-1])} and {_LABELS[-1]}"
