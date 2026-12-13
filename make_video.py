import subprocess, pathlib
segs=[
 ("screenshots/01-home.png","This is LongTail, a due-diligence agent for Solana tokens, built for the Superteam Long Tail track with CoinGecko data."),
 ("screenshots/02-result.png","Type a token like Bonk. The agent pulls live CoinGecko price, market cap, volume and category comparables, then writes a memo where every number is traceable."),
 ("screenshots/03-onchain.png","Then it reads the Solana mint onchain: real supply, mint authority, freeze authority and holder concentration, straight from Solana mainnet RPC."),
 ("screenshots/01-home.png","Risk flags cover thin turnover, dilution overhang, sharp moves and live authorities. Clean checks are not a buy signal. Data by CoinGecko. Try it live from the repo README."),
]
work=pathlib.Path("/tmp/ltvid"); work.mkdir(exist_ok=True)
parts=[]
for i,(img,text) in enumerate(segs):
    mp3=work/f"s{i}.mp3"
    mp3.exists() or subprocess.run(["/opt/hatch/bin/tts","speak","--language","en","--text-stdin","--output",str(mp3)],input=text.encode(),check=True)
    dur=float(subprocess.check_output(["ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0",str(mp3)]))
    out=work/f"p{i}.mp4"; frames=int((dur+0.6)*30)
    subprocess.run(["ffmpeg","-y","-v","error","-loop","1","-i",img,"-i",str(mp3),
      "-filter_complex",f"[0:v]scale=1408:792,crop=1280:720,zoompan=z='min(zoom+0.0006,1.06)':d={frames}:s=1280x720:fps=30,format=yuv420p[v]",
      "-map","[v]","-map","1:a","-t",str(dur+0.6),"-c:v","libx264","-c:a","aac","-shortest",str(out)],check=True)
    parts.append(out); print(i,round(dur,1))
lst=work/"list.txt"; lst.write_text("".join(f"file '{p}'\n" for p in parts))
subprocess.run(["ffmpeg","-y","-v","error","-f","concat","-safe","0","-i",str(lst),"-c","copy","demo.mp4"],check=True)
print(subprocess.check_output(["ffprobe","-v","error","-show_entries","format=duration,size","-of","default=nw=1","demo.mp4"]).decode())
