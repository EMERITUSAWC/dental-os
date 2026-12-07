# Dental OS on AWS (one server, private PostgreSQL)

This kit builds, in one go, everything Dental OS needs on Amazon Web Services:

- one Ubuntu Server 24.04 server with a fixed public address, a firewall that allows only web traffic (ports 80 and 443) and no SSH port (you reach it with Session Manager)
- a private PostgreSQL 16 database on RDS: encrypted, not reachable from the internet, kept 14 days by RDS, with a final snapshot if the stack is ever deleted
- a daily encrypted snapshot of the server disk, kept 14 days (X-rays and documents live on that disk)
- a private bucket that holds the code, and a key that can only put and get objects in your off-site bucket
- a generated passphrase that locks the off-site copies

It uses the same install kit as a clinic's own server (`deploy/install-ubuntu.sh`), so the clinic-computer and AWS versions behave the same.

## Before you start

1. An AWS account, and a region. `af-south-1` (Cape Town) is the closest to Ghana but has to be switched on once under Account, AWS Regions. `eu-west-2` (London) works without that step.
2. A domain you control, for example `yourdomain.com`, so you can make `app.yourdomain.com` (and optionally `hq.yourdomain.com`).
3. A second S3 bucket for off-site copies, in a different region from the server, with "Block all public access" on. Give it any name, and write the name down.
4. Real patient data on a server outside the clinic's own country needs a legal basis first (in Ghana, the Data Protection Act, 2012). Start with made-up patients (`dos seed-demo`) until that is settled.

## Steps

1. Zip the Dental OS folder (or use GitHub's Download ZIP) and name the file `dental-os.zip`.
2. In the AWS console, open CloudFormation, then Create stack, then Upload a template file, and pick `deploy/aws/dental-os-aws.yaml`. Fill in the names and the off-site bucket. Create the stack. It takes about 15 to 25 minutes, most of it the database.
3. When it finishes, open the stack's Outputs. Copy `CodeBucketName` and `ServerAddress`.
4. Upload `dental-os.zip` to that code bucket (S3 console, Upload).
5. At your domain, make an A record for the app name (and the HQ name, if you set one) pointing at `ServerAddress`.
6. Open the server in EC2, Connect, Session Manager. Then run:

   ```
   sudo dental-os-bootstrap
   sudo -u dentalos /opt/dental-os/deploy/dos create-clinic
   sudo -u dentalos /opt/dental-os/deploy/dos create-user
   sudo -u dentalos /opt/dental-os/deploy/dos doctor
   ```

   `doctor` lists what is still to do. The same list is in the app under Settings, Ready to go live.

   The server also tries to install itself the first time it starts, before the code is uploaded and before its fixed address is attached, so that first try is expected to stop. That is why this step runs the install by hand.
7. Open Secrets Manager, find the secret named in the Outputs as `OffsitePassphraseSecret`, and print the value. Keep it on paper away from the server. Without it nobody can open the off-site copies.
8. In the first week, check Settings, Copies each morning, and read `/var/log/dental-os-bootstrap.log` if anything looks wrong.

Caddy asks for the website's certificate the first time someone opens the address, and only works once the A record points at the server. If you opened the address too early, wait a few minutes and try again.

## Updating

Upload a new `dental-os.zip` to the code bucket, then on the server run `sudo dental-os-bootstrap` again. Data and settings are kept.

## Many clinics

All clinics share the one database and server. For more clinics, pick a larger server and database size and turn on `DbMultiAz`, which keeps a standby copy of the database in a second zone. Change the sizes by updating the stack's parameters.

## What has not been proven

This kit was written and checked for mistakes with `cfn-lint` and by running its settings-writing step on sample data, but it has not been run in a real AWS account. Please treat the first launch as a test, with made-up patients:

- Check that RDS accepts the PostgreSQL version in `DbEngineVersion`. If it refuses, choose the newest 16.x in the RDS console.
- Dental OS was tested on PostgreSQL 16 using a small test driver. The real driver (`psycopg`) that this kit installs has not been run against RDS yet, so run the whole app once on made-up data before any real patient is entered.
- Check the app is really using PostgreSQL and not a SQLite file: after `create-clinic`, the file `/var/lib/dental-os/dental.sqlite` should not have been created. If it was, the app is ignoring `DATABASE_URL` and the settings in `/etc/dental-os.env` need checking.
- `flask backup` uses `pg_dump`, which the script installs with `postgresql-client`. After the first night, check Settings, Copies, and then do one restore drill (`dos offsite-drill`).
- The database password is generated once and kept in Secrets Manager. Unlike a password that RDS manages for you, it is not changed by itself, so the app keeps working. If you ever change it, run `sudo dental-os-bootstrap` again so the server picks up the new one.
- The daily disk snapshots find the disk by its `Backup` tag. After the first night, open EC2, Snapshots, and check one exists. If not, tag the server's disk `Backup` = `dental-os`.
- Do not delete the stack by habit: the database and the code bucket are set to be kept or snapshotted, and the server disk is kept too, so the data survives a mistake. Delete them by hand only on purpose.
