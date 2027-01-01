PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS supplier(
 supplier TEXT PRIMARY KEY, name TEXT
);
-- One row per documented source. No implicit approval from the master.
CREATE TABLE IF NOT EXISTS source(
 sku TEXT NOT NULL, supplier TEXT NOT NULL REFERENCES supplier, coo TEXT NOT NULL,
 approved INTEGER CHECK(approved IN (0,1)), evidence TEXT,
 price REAL CHECK(price>0), currency TEXT, fx REAL CHECK(fx>0),
 moq INTEGER CHECK(moq>=0), mov REAL CHECK(mov>=0),
 days INTEGER CHECK(days>0), review INTEGER CHECK(review>0),
 calendar INTEGER CHECK(calendar>0), capacity INTEGER CHECK(capacity>0),
 freight REAL CHECK(freight>=0), pack INTEGER CHECK(pack>0),
 PRIMARY KEY(sku,supplier,coo),
 CHECK(approved IS NOT 1 OR length(trim(coalesce(evidence,'')))>0)
);
CREATE TABLE IF NOT EXISTS po(
 supplier TEXT NOT NULL REFERENCES supplier, po TEXT NOT NULL,
 ordered_on TEXT NOT NULL, PRIMARY KEY(supplier,po)
);
CREATE TABLE IF NOT EXISTS po_line(
 supplier TEXT NOT NULL,po TEXT NOT NULL,line TEXT NOT NULL,sku TEXT NOT NULL,
 promised TEXT NOT NULL,ordered INTEGER NOT NULL CHECK(ordered>0),
 PRIMARY KEY(supplier,po,line), FOREIGN KEY(supplier,po) REFERENCES po
);
CREATE TABLE IF NOT EXISTS delivery(
 supplier TEXT NOT NULL,po TEXT NOT NULL,line TEXT NOT NULL,event TEXT NOT NULL,
 kind TEXT NOT NULL CHECK(kind IN ('RECEIPT','CANCEL')),
 actual TEXT NOT NULL,quantity INTEGER NOT NULL CHECK(quantity>0),
 amount REAL CHECK(amount>=0),currency TEXT,
 PRIMARY KEY(supplier,po,line,event), FOREIGN KEY(supplier,po,line) REFERENCES po_line
);
CREATE TABLE IF NOT EXISTS item_master(
 workbook TEXT NOT NULL,sku TEXT NOT NULL,supplier TEXT NOT NULL REFERENCES supplier,
 coo TEXT NOT NULL,days INTEGER NOT NULL CHECK(days>=0),PRIMARY KEY(workbook,sku)
);
