import pathlib, subprocess, textwrap
from PIL import Image, ImageDraw, ImageFont
base=pathlib.Path(__file__).resolve().parent
work=pathlib.Path("/tmp/ltvid2"); work.mkdir(exist_ok=True)
FB="/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FR="/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
def font(p,s): return ImageFont.truetype(p,s)
def wrap(d,text,f,x,y,w,color,lh=1.25):
    for para in text.split("\n"):
        for line in textwrap.wrap(para,width=max(10,int(w/(f.size*0.52)))) or [""]:
            d.text((x,y),line,font=f,fill=color); y+=int(f.size*lh)
    return y
def frame(idx,title,body,img_path,crop=None):
    im=Image.new("RGB",(1280,720),(248,250,253)); d=ImageDraw.Draw(im)
    d.rectangle([0,0,1280,64],fill=(255,255,255)); d.line([0,64,1280,64],fill=(230,235,240),width=2)
    d.ellipse([28,18,54,44],fill=(75,204,0)); d.text((36,20),"L",font=font(FB,20),fill=(255,255,255))
    d.text((64,20),"LongTail",font=font(FB,24),fill=(13,20,33))
    d.text((190,26),"Solana token due diligence",font=font(FR,17),fill=(88,102,126))
    d.rounded_rectangle([1120,18,1252,46],radius=14,fill=(233,251,227),outline=(184,236,171))
    d.text((1152,23),"● LIVE",font=font(FB,16),fill=(30,122,0))
    y=wrap(d,title,font(FB,40),56,110,560,(13,20,33),1.15)
    wrap(d,body,font(FR,24),56,y+22,560,(51,65,85),1.4)
    d.text((56,660),"Data powered by CoinGecko · On-chain data powered by GeckoTerminal",
           font=font(FR,16),fill=(88,102,126))
    if img_path:
        src=Image.open(img_path).convert("RGB")
        if crop: src=src.crop(crop)
        src.thumbnail((460,540))
        x=1280-56-src.width; yy=96
        d.rounded_rectangle([x-8,yy-8,x+src.width+8,yy+src.height+8],radius=18,fill=(255,255,255),outline=(220,228,238),width=2)
        im.paste(src,(x,yy))
    out=work/f"f{idx}.png"; im.save(out); return out

segs=[
 ("Check a Solana token before you trust it",
  "LongTail is a due-diligence agent built for the Superteam Long Tail track. Live CoinGecko market data, plus a direct Solana onchain read.",
  "This is LongTail, a due diligence agent for Solana tokens, built for the Superteam Long Tail track with CoinGecko data.",
  base/"superteam-coingecko-desktop.png",(0,0,1280,1050)),
 ("Ticker, mint address, or coin id",
  "Type JUP, paste a Solana mint address, or use a CoinGecko coin id. Search and the contract endpoint resolve it. Price, rank, 7-day sparkline and same-category comparables come back live.",
  "Type a ticker like JUP, paste a Solana mint address, or use a coin id. CoinGecko search and the contract endpoint resolve it, with live price, rank, sparkline and comparables.",
  base/"superteam-coingecko-mobile-full.png",(0,0,390,1500)),
 ("Real DEX liquidity, not a proxy",
  "GeckoTerminal pool data: BONK total reserve about $1.26M, deepest pool Bonk / SOL on Orca. JUP about $2.94M. Thin liquidity versus market cap is flagged WATCH.",
  "New: real DEX liquidity from GeckoTerminal. Bonk holds about one point two six million dollars of pool reserve, Jupiter about two point nine four million. Thin liquidity is flagged, honestly.",
  base/"superteam-coingecko-desktop.png",(0,650,1280,1400)),
 ("Onchain checks, every figure linked",
  "Mint and freeze authority, supply and top-5 holder concentration from Solana mainnet. Every number in the memo links to CoinGecko, Solscan or GeckoTerminal. Clean checks are not a buy signal.",
  "On Solana it reads mint and freeze authority, supply and holder concentration. Every figure in the memo links to its source. Clean checks are not a buy signal. Try it live from the repo README.",
  base/"superteam-coingecko-mobile-full.png",(0,1200,390,2700)),
]
parts=[]
for i,(title,body,narr,img,crop) in enumerate(segs):
    f=frame(i,title,body,img,crop)
    mp3=work/f"s{i}.mp3"
    subprocess.run(["/opt/hatch/bin/tts","speak","--language","en","--text-stdin","--output",str(mp3)],
                   input=narr.encode(),check=True)
    dur=float(subprocess.check_output(["ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0",str(mp3)]))
    out=work/f"p{i}.mp4"; frames=int((dur+0.7)*30)
    subprocess.run(["ffmpeg","-y","-v","error","-loop","1","-i",str(f),"-i",str(mp3),
      "-filter_complex",f"[0:v]scale=1280:720,fps=30,format=yuv420p[v]",
      "-map","[v]","-map","1:a","-t",str(dur+0.7),"-c:v","libx264","-c:a","aac","-shortest",str(out)],check=True)
    parts.append(out); print(i,round(dur,1))
lst=work/"list.txt"; lst.write_text("".join(f"file '{p}'\n" for p in parts))
dest=base/"demo.mp4"
subprocess.run(["ffmpeg","-y","-v","error","-f","concat","-safe","0","-i",str(lst),"-c","copy",str(dest)],check=True)
print(subprocess.check_output(["ffprobe","-v","error","-show_entries","format=duration,size","-of","default=nw=1",str(dest)]).decode())
# contact sheet for frame check
subprocess.run(["ffmpeg","-y","-v","error","-i",str(dest),"-vf","fps=1/12,scale=426:240,tile=4x1","-frames:v","1",
                str(work/"frames.png")],check=True)
print("done")
