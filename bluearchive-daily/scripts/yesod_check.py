"""Read-only lookup of attempted inputs. No ADB, automation, or permission inference."""
import argparse, csv, json
from pathlib import Path
from raid_axis import clock_ms

DATA=Path(__file__).resolve().parents[1]/"presets"/"yesod-tm.csv"

def table(team,source="mock"):
    if source not in ("mock","official"):
        raise ValueError("Choose mock or official")
    with (DATA if source=="mock" else DATA.with_name("yesod-live.csv")).open(encoding="utf-8-sig",newline="") as f:
        rows=[r for r in csv.DictReader(f) if r["team"]==str(team)]
    if not rows or [int(r["step"]) for r in rows]!=list(range(1,len(rows)+1)):
        raise ValueError("Missing or incomplete team")
    times=[clock_ms(r["input_clock"]) for r in rows]
    if times!=sorted(times,reverse=True):
        raise ValueError("Bad countdown order")
    return rows

def review(team,clock,cost=None,card_still=False,red=False,source="mock"):
    ms=clock_ms(clock)
    if ms>270000 or (cost is not None and not 0<=cost<=10):
        raise ValueError("Check observed countdown or cost")
    rows=table(team,source)
    near=min(range(len(rows)),key=lambda i:abs(ms-clock_ms(rows[i]["input_clock"])))
    notes=[]
    if team==1:
        if 120000<=ms<=125000 and cost is not None and cost<4.20:
            notes.append("水未花右下红柱前有减费失效风险。仅在模拟战试验等到 4.20 费。")
        if 115000<=ms<=122000 and card_still:
            notes.append("已尝试出牌却未换卡。暂停查扣费与柱血，不要沿用下一条。")
        if 100000<=ms<=107000 and red:
            notes.append("第三轮仍剩右下红柱。暂停复查地面、柱血与房间剩余时间。")
    return {"source":source,"team":team,"clock":clock,"warnings":notes,
            "nearest_input":int(rows[near]["step"]),
            "reference_only":rows[max(0,near-1):near+2],
            "note":("模拟战" if source=="mock" else "正式战")+"输入前采样。仅作对照，需按现场核对手牌、机关和命中。"}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--team",type=int,required=True,choices=(1,2,3,4))
    p.add_argument("--source",choices=("mock","official"),default="mock")
    p.add_argument("--clock",required=True)
    p.add_argument("--cost",type=float)
    p.add_argument("--mika-still-in-hand",action="store_true")
    p.add_argument("--right-red-full",action="store_true")
    a=p.parse_args()
    try:
        print(json.dumps(review(a.team,a.clock,a.cost,a.mika_still_in_hand,a.right_red_full,a.source),ensure_ascii=False,indent=2))
    except (ValueError,OSError,KeyError) as ex:
        p.error(str(ex))

if __name__=="__main__":
    main()
