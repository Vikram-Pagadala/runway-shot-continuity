# Contributor roadmap

These are proposed enhancements, not shipped features. Discuss scope in an issue first.

- **Good first issue — Report unused scenes.** Add a non-blocking warning for declared scene IDs never used by a shot, without mixing warnings into CSV or Markdown stdout. Test both used and unused scenes.
- **Good first issue — Explain all input errors.** Add an optional collect-errors mode with field-qualified diagnostics for independent structural problems. Keep default behavior backward compatible and avoid derived timeline errors if prerequisites are invalid.
- **Help wanted — Export simple timeline markers.** Add an original JSON marker export with shot ID, scene, in/out milliseconds and transition. Verify round-trip timestamps and no external execution. Do not claim compatibility with a video-editor format unless tested.
