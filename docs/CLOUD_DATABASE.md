# Cloud database

How to keep a copy of the **synthetic** sample in TiDB Cloud Starter, a free hosted
database that understands MySQL. Every step happens in the browser.

> **Not set up yet.** Nothing has been created so far. The steps were rehearsed on
> TiDB 7.5 and 8.5 on a test machine with the service's rules: encrypted connections
> only, its password policy and its user names, also over a slow line. The service
> itself has not been tried. The names of its menus come from its documentation
> (December 2026).

Original Olist data never goes there: the database has no schema for it, and the
pipeline refuses to send it to another computer.

## Cost

Nothing, and no payment card is needed while the **spending limit is 0**. The free plan
includes 50 million request units a month and 5 GiB of rows
([plans](https://docs.pingcap.com/tidbcloud/select-cluster-tier)). One pipeline run took
about 2,750 units on a local TiDB 8.5, and the sample takes a few MiB. If the free
amount is ever used up, the database refuses new connections until the next month.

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
   without `'` and `\`.
2. Open **SQL Editor** in the menu of the instance. If it offers AI features first, close
   that dialog; they then stay off.
3. Paste all of [`config/tidb/setup_cloud.example.sql`](../config/tidb/setup_cloud.example.sql)
   and replace `<PREFIX>` everywhere, `<APP_PASSWORD>` and `<BI_PASSWORD>`.
4. Run everything with Shift+Ctrl+Enter (⇧⌘Enter on a Mac). Every statement must succeed.
5. The editor keeps its files, so remove the one with the passwords: under **SQL Files**,
   add an empty file with **+**, then choose **… → Delete** next to the old one.

| Account | Raw layer | Staging | Warehouse |
|---|---|---|---|
| `<PREFIX>.olist_app`, the pipeline | create tables, read and add rows; never change or delete them | all | all |
| `<PREFIX>.olist_bi`, dashboards and reports | – | – | read |

## 3. Load the sample and check it

Open a [codespace](../README.md#browser-set-up-github-codespaces-synthetic-data-only)
and a new terminal in it. What you enter below counts only in this terminal and is not
saved. Replace `<HOST>` and `<PREFIX>`. The second command waits for the password: paste
it and press Enter. Nothing is shown.

```bash
export OLIST_DB_HOST=<HOST> OLIST_DB_PORT=4000 OLIST_DB_USER=<PREFIX>.olist_app
```

```bash
read -rsp "Password of olist_app: " OLIST_DB_PASSWORD && export OLIST_DB_PASSWORD
```

| Command | Must show |
|---|---|
| `.venv/bin/olist-check-config` | your host, and `db.tls  required, certificate checked …` |
| `.venv/bin/olist-pipeline run --sample --schema-prefix olist_test` | `156 checks, … 0 failed` |
| `.venv/bin/olist-admin check-permissions --schema-prefix olist_test` | `OK: raw source records are insert-only.` |
| `.venv/bin/python scripts/ci/verify_kpis.py --label "TiDB Cloud"` | `10 KPI views, identical to the committed report` |

Stop if one of them does not. The last line proves that the cloud copy gives the same
KPIs as MySQL 8.

To try the read-only account too, build the [dashboard](DASHBOARD.md) from the cloud copy:

```bash
export OLIST_DB_BI_USER=<PREFIX>.olist_bi
```

```bash
read -rsp "Password of olist_bi: " OLIST_DB_BI_PASSWORD && export OLIST_DB_BI_PASSWORD
```

```bash
.venv/bin/olist-dashboard
```

Do not run `pytest` in this terminal, because the tests empty the schemas that they use.
Close it when you are done. The others keep using the codespace's own database.

## What protects it

| Risk | Protection |
|---|---|
| Somebody pretends to be the server, or listens in | The connection must be encrypted, and the server must prove its name with a certificate. No setting turns this off. A server that fails learns neither the user name nor the password |
| The server falls silent | The pipeline gives up after 10 seconds without a connection or 5 minutes without an answer |
| Original data is sent by mistake | The pipeline refuses, and there is no schema for it |
| Strangers try to log in | GitHub's machines have no fixed addresses, so the database accepts connections from everywhere. Only the two accounts of step 2 have a password, so make both long and random |
| A password leaks | It opens synthetic data only. To change it, run `ALTER USER '<PREFIX>.olist_app'@'%' IDENTIFIED BY '<NEW_PASSWORD>';` in the SQL editor; `olist_bi` works the same way |
| An account reads more than it may | TiDB 8.5 has [such a gap](DATA_ENGINEERING.md#tidb). Nothing but the sample may be stored there |

[Database connections](DATA_ENGINEERING.md#database-connections) has the exact rules.

## When something goes wrong

| Message | Meaning |
|---|---|
| `Your password does not satisfy the current policy requirements` | One password breaks the rules in step 2. Neither account was created; correct it and run everything again |
| `Operation CREATE USER failed` | The accounts exist already. To start again, first run the `DROP USER` line from the top of the script |
| `certificate verify failed: Hostname mismatch` | The host is not the one that **Connect** shows |
| `certificate verify failed: unable to get local issuer certificate` | This computer does not know the issuer, which can happen on Windows. Save [ISRG Root X1](https://letsencrypt.org/certs/isrgrootx1.pem) and put its path in `OLIST_DB_SSL_CA` |
| `SSL is required` | The server offers no encryption, so it is not TiDB Cloud's. Check host and port |
| `Access denied` | The user name lacks the prefix, or the password is wrong |
| `The read operation timed out` | The server fell silent. Run the pipeline again; it is safe to repeat |

If the SQL editor refuses a statement of the script, stop there. The script also runs in
any MySQL client as `<PREFIX>.root`, which then needs the password from **Connect**.

## Remove it

On **My TiDB**, choose **… → Delete** in the row of the instance, type the name that the
dialog shows and confirm. This deletes everything in it for good. The repository can
create all of it again.

Sources in TiDB Cloud's documentation:
[creating an instance](https://docs.pingcap.com/tidbcloud/create-tidb-cluster-serverless),
[connecting](https://docs.pingcap.com/tidbcloud/connect-via-standard-connection-serverless),
[certificates](https://docs.pingcap.com/tidbcloud/secure-connections-to-serverless-clusters),
[SQL Editor](https://docs.pingcap.com/tidbcloud/explore-data-with-chat2query),
[limits](https://docs.pingcap.com/tidbcloud/serverless-limitations) and
[deleting](https://docs.pingcap.com/tidbcloud/delete-tidb-cluster).
