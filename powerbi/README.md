# powerbi/

Power BI assets, built on Windows in Phase 7.

- Commit **`.pbit` templates only**. A `.pbix` in Import mode embeds the full
  Olist dataset, so `.gitignore` blocks `*.pbix`.
- Planned contents: a template report (`.pbit`), a DAX measure library
  (`measures.md`), a theme (`theme.json`) and connection notes for the MySQL
  connector.
- Use a **read-only** MySQL account for Power BI (see
  `config/mysql/create_app_user.example.sql`).
