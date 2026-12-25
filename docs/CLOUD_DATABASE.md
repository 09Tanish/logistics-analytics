# Cloud database

How to keep a copy of the **synthetic** sample in TiDB Cloud Starter, a free hosted
database that understands MySQL. You set it up once, in the browser. After that, CI loads
the copy again and checks it after every change to the base branch.

> **Deferred.** The copy is not set up, and nothing in the project needs it.
>
> **Does the copy exist?** Look at the job **Cloud copy (TiDB Cloud)** in the newest
> [CI run of the base branch](https://github.com/09Tanish/logistics-analytics/actions/workflows/ci.yml?query=branch%3Afeature%2Fphase-1-foundation).
> Green: the copy is loaded and gives the same KPIs as MySQL 8. Red: do not use it.
> Skipped: a check before it failed, or step 3 has not been done.

The menu names below come from the documentation of TiDB Cloud and GitHub (December 2026).

Original Olist data never goes there: the database has no schema for it, and the
pipeline refuses to send it to another computer.

## Cost

Nothing, and no payment card is needed while the **spending limit is 0**. The free plan
includes 50 million request units a month and 5 GiB of rows
([plans](https://docs.pingcap.com/tidbcloud/select-cluster-tier)). One load with all its
checks took about 8,400 units on a local TiDB 8.5, and the sample takes a few MiB. If the
free amount is ever used up, the database refuses new connections until the next month.

## 1. Create the database

1. Sign up at [tidbcloud.com](https://tidbcloud.com/) with GitHub, Google, Microsoft or
   an email address. It may create an instance named `Instance0` for you; this guide
   does not use it.
2. On **My TiDB**, choose **Create Resource** and **Starter**, fill in the form and
   choose **Create**:

   | Field | Value |
   |---|---|
   | Name | `olist-synthetic` |
   | Cloud provider | **AWS**, because the SQL editor of step 2 exists only there |
   | Region | any, for example N. Virginia (`us-east-1`). Distance matters little: with 250 ms per round trip, the pipeline took two minutes |
   | Spending limit | **0** |

3. Open the instance and choose **Connect**. Keep the connection type **Public** and note
   two things: the **host** (`gateway01.….prod.aws.tidbcloud.com`) and the **prefix**, which
   is the part of the user name before the dot. Do not generate a password. That one is for
   the administrator account `root`, which cannot log in from outside without it.

## 2. Create the schemas and accounts

1. Let a password manager generate two different passwords of at least 16 characters,
   with upper-case letters, lower-case letters, digits and special characters, but
   without `'`, `\` and `;`.
2. Copy all of [`config/tidb/setup_cloud.example.sql`](../config/tidb/setup_cloud.example.sql)
   into an empty window of a text editor on your computer, such as Notepad. Replace
   `<PREFIX>` everywhere (Ctrl+H in Notepad), `<APP_PASSWORD>` and `<BI_PASSWORD>`. Never
   edit the file on GitHub, where everybody would see the passwords.
3. In the instance, open **SQL Editor** in the menu on the left. If it offers AI features
   first, close that dialog; they then stay off.
4. Paste the text and run everything with Shift+Ctrl+Enter (⇧⌘Enter on a Mac). Every
   statement must succeed. Then close the text editor without saving.
5. The SQL editor keeps its files, so remove the one with the passwords: under **SQL Files**,
   add an empty file with **+**, then choose **… → Delete** next to the old one.

| Account | Raw layer | Staging | Warehouse |
|---|---|---|---|
| `<PREFIX>.olist_app`, the pipeline | create tables, read and add rows; never change or delete them | all | all |
| `<PREFIX>.olist_bi`, dashboards and reports | – | – | read |

## 3. Give GitHub the logins

GitHub keeps them in an *environment* that hands them to the base branch only.

1. Open [Settings → Environments](https://github.com/09Tanish/logistics-analytics/settings/environments)
   of the repository and choose **New environment**. Enter exactly `tidb-cloud` and choose
   **Configure environment**.
2. In the list under **Deployment branches**, choose **Selected branches and tags**, then
   **Add deployment branch or tag rule**. Keep the type **Branch**, enter
   `feature/phase-1-foundation` and choose **Add rule**.
3. Under **Environment secrets**, choose **Add environment secret** once for every row:

   | Name | Value |
   |---|---|
   | `TIDB_HOST` | the host from step 1 |
   | `TIDB_PREFIX` | the prefix from step 1, without the dot |
   | `TIDB_APP_PASSWORD` | the password of `olist_app` |
   | `TIDB_BI_PASSWORD` | the password of `olist_bi` |

Do not store them under **Secrets and variables → Actions**, where every branch gets
them. CI fails if one of them is there, or if another branch may use the environment.

## 4. Load the sample

Merge a pull request, or open
[Actions → CI](https://github.com/09Tanish/logistics-analytics/actions/workflows/ci.yml),
choose **Run workflow** and the branch `feature/phase-1-foundation`. When all other jobs
have passed, **Cloud copy (TiDB Cloud)** loads the sample and checks it:

| Check | Passes only if |
|---|---|
| Data quality | none of the 156 checks fails, and the report is identical to the one from MySQL 8 |
| KPIs | all 10 views give exactly the KPIs of MySQL 8 |
| Raw data | the pipeline cannot change or delete it, or drop its tables |
| Server | it enforces the CHECK rules, numbers the runs in order, and lets the read-only account read nothing but the warehouse |
| Dashboard | the page built with the read-only account shows the same numbers |

The summary of the run also shows how long the first answer of the database took.
TiDB Cloud
[shuts it down](https://docs.pingcap.com/developer/dev-guide-sample-application-python-sqlalchemy)
after 5 minutes without a connection, so it usually has to start again first.

## 5. Look at the data

Run a query in the SQL editor, for example:

```sql
SELECT * FROM olist_test_warehouse.kpi_by_month ORDER BY calendar_month;
```

The answer equals the [KPI report](reports/kpi_report_synthetic.md), and
[KPIS.md](KPIS.md) explains every view. The numbers are random test data. Only read here:
the next load rebuilds staging and warehouse, but never repairs raw data.

## What protects it

| Risk | Protection |
|---|---|
| Somebody pretends to be the server, or listens in | The connection must be encrypted, and the server must prove its name with a certificate. No setting turns this off. A server that fails learns neither the user name nor the password |
| Original data is sent by mistake | CI has none, the pipeline refuses to send it, and there is no schema for it |
| Changed code reads the passwords | GitHub gives them to jobs of the base branch only, and one job asks for them, after all others have passed. A pull request gets none, even if it changes that job. CI checks the rule in every run |
| The public log shows a password | No step prints one, and GitHub replaces all four values with `***` |
| Strangers try to log in | GitHub's machines have no fixed addresses, so the database accepts connections from everywhere. Only the two accounts of step 2 have a password, so make both long and random |
| A password leaks | It opens synthetic data only. To change it, run `ALTER USER '<PREFIX>.olist_app'@'%' IDENTIFIED BY '<NEW_PASSWORD>';` in the SQL editor (`olist_bi` works the same way), delete that SQL file, and enter the new password in the environment on GitHub |
| An account reads more than it may | TiDB 8.5 has [such a gap](DATA_ENGINEERING.md#tidb). Nothing but the sample may be stored there |
| The server falls silent | The pipeline gives up after 10 seconds without a connection or 5 minutes without an answer, and the job after 30 minutes |

[Database connections](DATA_ENGINEERING.md#database-connections) has the exact rules.

## When something goes wrong

In the SQL editor:

| Message | Meaning |
|---|---|
| `Your password does not satisfy the current policy requirements` | One password breaks the rules in step 2. Neither account was created; correct it and run everything again |
| `Operation CREATE USER failed` | The accounts exist already. To start again, first run the `DROP USER` line from the top of the script |

In CI:

| Message | Meaning |
|---|---|
| `The environment tidb-cloud does not exist yet` | Step 3 has not been done. That is no error; there is just no copy |
| `Only the branch … may get the secrets` | The rule for the branch in step 3 is missing, or there is more than this one |
| `A secret … is stored for the whole repository` | Delete it under **Secrets and variables → Actions**. The environment is the right place |
| `TIDB_… must be …`, `TIDB_… is missing` | This secret is wrong. GitHub never shows its value, so enter it again |
| `Access denied` | The prefix or this password is wrong |
| `No answer after … s` | The database is waking up. If the job gives up after 3 minutes, look at the instance on **My TiDB**; the free amount may be used up |
| `the CHECK rule … lets a wrong value pass` | Run `SET GLOBAL tidb_enable_check_constraint = ON;` in the SQL editor, then CI again |
| `rights of the read-only account`, `forbidden granted` | Somebody changed the accounts. Run the `DROP USER` line from the top of the script, then the script again |
| `the KPIs differ`, `differs from the committed report` | The copy does not match MySQL 8. Do not use it; MySQL's numbers are the right ones |
| `The read operation timed out` | The server fell silent. Run CI again; a load is safe to repeat |

If the SQL editor refuses a statement of the script, stop there. The script also runs in
any MySQL client as `<PREFIX>.root`, which then needs the password from **Connect**.

## Remove it

1. On GitHub, open **Settings → Environments** and delete `tidb-cloud` with the bin icon.
   Its secrets go with it, and CI no longer loads the copy.
2. On **My TiDB**, choose **… → Delete** in the row of the instance, type the name that
   the dialog shows and confirm. This deletes everything in it for good. The repository
   can create all of it again.

Sources: GitHub on
[environments](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments)
and [secrets](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/use-secrets);
TiDB Cloud on
[creating an instance](https://docs.pingcap.com/tidbcloud/create-tidb-cluster-serverless),
[connecting](https://docs.pingcap.com/tidbcloud/connect-via-standard-connection-serverless),
[certificates](https://docs.pingcap.com/tidbcloud/secure-connections-to-serverless-clusters),
[SQL Editor](https://docs.pingcap.com/tidbcloud/explore-data-with-chat2query),
[limits](https://docs.pingcap.com/tidbcloud/serverless-limitations) and
[deleting](https://docs.pingcap.com/tidbcloud/delete-tidb-cluster).
