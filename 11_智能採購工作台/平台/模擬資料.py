"""TEST ONLY. Deterministic sample, independent of company data."""
from openpyxl import Workbook
import random

def create(path):
    rng=random.Random(2027)
    book=Workbook()
    sales=book.active
    sales.title="Forecast vs Sales Table"
    sales.append(["Item","Week","Forecast Type","Forecast Qty (Unit)","Sales Qty (Unit)","ASP","Source"])
    master=book.create_sheet("Item Master")
    master.append(["Item Code","DEPT Name","Brand","Supplier","COO","Leadtime (Days)"]+[f"Test{i}" for i in range(6)])
    packs=book.create_sheet("MOQ Sample")
    packs.append(["Source","Supplier","Item","Case","A","B","C","D","Max Cases per 20ft Containers"])
    for i in range(48):
        sku=f"TEST{i+1:03}"
        sid=f"DEMO-{chr(65+i%16)}"
        origin=["Australia","France","Italy","Japan","Korea","Spain","Thailand","UK"][i%8]
        master.append([sku,"TEST ONLY","Sample",sid,origin,7*(1+i%5)])
        packs.append(["TEST ONLY",sid,sku,str(6*(1+i%3)),None,None,None,None,f"{480+i%5*60} Cases"])
        for w in range(1,53):
            level=9+(i*43)%230+(420 if i%3==0 else 0)
            q=max(0,level+rng.randint(-30,30))
            sales.append([sku,w,"TEST ONLY",max(0,level+rng.randint(-32,40)),q,8+i%10,"TEST ONLY"])
    book.save(path)
