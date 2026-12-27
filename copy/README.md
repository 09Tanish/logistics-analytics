# powerbi/

The Power BI report as a **Power BI project**: text files for the model and the
report, with no data inside. Each user loads the data from their own MySQL.

| Path | Content |
|---|---|
| `olist.pbip` | Open this file in Power BI Desktop |
| `olist.SemanticModel/` | Model: queries, tables, relationships, measures |
| `olist.Report/` | Report pages |
| [measures.md](measures.md) | All measures |

See also [docs/POWERBI.md](../docs/POWERBI.md) (pages, how to read them) and
[docs/POWERBI_MODEL.md](../docs/POWERBI_MODEL.md) (tables and relationships).

The project replaces the earlier plan to commit only a `.pbit` template: a
template is one binary file, while changes to text files can be reviewed and tested.

> **What is tested.** A GitHub computer opens this project in Power BI Desktop, loads the
> synthetic sample and compares every measure with SQL
> ([how](../docs/POWERBI.md#how-the-numbers-are-checked)). It has no MySQL, so the steps
> below that need the MySQL connector (installation, sign-in, refresh, messages) are **not
> tested**, also not on the owner's computer. They come from general knowledge of the
> product, and names of menus can differ in your version.

## Set up (Windows, once)

1. **Power BI Desktop**: install the current version. Older versions may not open
   `.pbip` projects, or only after you switch them on in *File > Options and
   settings > Options > Preview features*.
2. **MySQL Connector/NET** from Oracle (<https://dev.mysql.com/downloads/connector/net/>).
   Power BI's MySQL connector needs it. Restart Power BI Desktop afterwards.
3. **Read-only account.** Open
   [config/mysql/create_bi_user.example.sql](../config/mysql/create_bi_user.example.sql)
   in MySQL Workbench as an administrator, replace `<BI_PASSWORD>` and run it. Do
   not save the edited file in the repository. The account `olist_bi` can read the
   warehouse and its views, and nothing else.
4. **Load the warehouse**: `olist-pipeline run` (original data), or
   `olist-pipeline run --sample --schema-prefix olist_test` (synthetic sample).

## Open and load

1. Open `powerbi\olist.pbip`. The report is empty until the first refresh.
2. *Home > Transform data > Edit parameters*:

   | Parameter | Value |
   |---|---|
   | `MySQL server` | `127.0.0.1:3306`, as host:port. Change it only if your MySQL uses another port |
   | `Warehouse schema` | `olist_warehouse` = original data, `olist_test_warehouse` = SYNTHETIC sample |

3. *Home > Refresh*. When asked to sign in, choose **Database** on the left (not
   Windows), user `olist_bi` and its password. Windows stores the sign-in for your
   user account; it is not written into the project. Never type a password into a
   parameter or a query.
4. If asked for a **privacy level**, choose *Organizational* for the MySQL server.
   All data comes from this one source. *Public* would be wrong for original data.
5. Look at the label in the header:

   | Label | Meaning |
   |---|---|
   | `SYNTHETIC sample data (not real Olist data)` | The schema name starts with `olist_test`. The numbers say nothing about Olist |
   | `Original Olist data. Keep this file on your computer.` | Any other schema. Do not share pages, screenshots or exports |

   The label comes from the schema name. It does not check the data itself.

## Refresh

1. Run `olist-pipeline run` and wait until it ends. It rebuilds the warehouse and
   then runs the data-quality checks.
2. Only if it finished without errors: *Home > Refresh* in Power BI Desktop.

Do not refresh during a run: the tables and KPI views are dropped and created again,
so a refresh fails or could mix old and new tables. If a refresh reports an error, do
not use the report until a later refresh succeeds.

**Switch between original and synthetic data:** change `Warehouse schema`, apply,
refresh, and check the label. Power BI may ask you to sign in again, because it
stores the sign-in for each server and database. Before you commit, set the parameter
back to `olist_warehouse`.

## If something goes wrong

| Message or symptom | What to do |
|---|---|
| The connector needs additional components, or a provider is not installed | Install MySQL Connector/NET (step 2) and restart Power BI Desktop. If it is still not found, repair the installation or try another version of the connector |
| `Warehouse table not found` | Wrong `Warehouse schema` (write it in lower case), the pipeline is running or stopped with an error, or the account may not read the table. Run the pipeline, and the account script again |
| Access denied for user `olist_bi` | *File > Options and settings > Data source settings*, select the server, *Edit permissions* or *Clear permissions*, then sign in again with *Database* |
| Access denied although the password is right | The account is valid for `localhost` only. If your MySQL uses `skip_name_resolve`, `127.0.0.1` does not count as `localhost`: an administrator can create the same account for `'olist_bi'@'127.0.0.1'` |
| Unable to connect to any of the specified MySQL hosts | Start the MySQL service and check the port in `MySQL server` |
| No encrypted connection possible | Power BI offers an unencrypted one. Accept only if MySQL runs on this computer (`127.0.0.1`) |
| Unknown database | The schema does not exist yet: run the pipeline |

## What never to commit

- `.pbix` files: they contain the imported data. Do not use *Save as* `.pbix` in the
  repository. (`.pbit` templates hold no data and are allowed, but not needed.)
- `.pbi/` folders: `cache.abf` holds the **imported data**, the other files are local
  settings.
- Screenshots, PDFs and exported tables of original data, anywhere in the repository.
- Tables made with *Enter data*, and passwords in queries.

`.gitignore` hides the `.pbix` and `.pbi/` files, and the repository guard blocks them,
rows typed into the model, passwords in queries, and pictures and exports in
`powerbi/`. **The guard cannot recognise everything**: Power BI also saves the values
you pick in filters and slicers, and any text you type on a page. Read `git diff`
before you commit, and commit only changes you made on purpose. It is safest to edit
the report with the synthetic sample loaded.

**Publishing is not part of this project.** *Publish* uploads the imported data to the
Power BI service, and original data must stay on your computer. Keep the report local.
