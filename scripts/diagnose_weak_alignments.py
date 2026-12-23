import json
import argparse
from pathlib import Path

def format_timestamp(ms):
    seconds = int((ms / 1000) % 60)
    minutes = int((ms / (1000 * 60)) % 60)
    hours = int((ms / (1000 * 60 * 60)) % 24)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"

def diagnose_weak_alignments(video_id, threshold=0.70, limit=20):
    proposals_file = Path(f"/Users/yuvi/dev/khoji/data/phase1/youtube_caption_teacher/{video_id}/caption_phrase_proposals.v4.jsonl")
    corpus_file = Path("/Users/yuvi/dev/khoji/data/shabados/sggs.jsonl")
    
    if not proposals_file.exists():
        print(f"Error: Proposals file not found at {proposals_file}")
        return

    # Load corpus titles for context
    sggs_meta = {}
    if corpus_file.exists():
        with open(corpus_file, "r", encoding="utf-8") as f:
            for line in f:
                sh = json.loads(line)
                sggs_meta[sh["shabad_id"]] = {
                    "title": sh.get("title"),
                    "ang": sh.get("ang")
                }

    print(f"=== Weak Alignment Diagnostics for Video: {video_id} (Threshold < {threshold:.1%}) ===")
    
    weak_proposals = []
    with open(proposals_file, "r", encoding="utf-8") as f:
        for line in f:
            data = json.loads(line)
            confidence = data.get("confidence", 0.0)
            
            if confidence < threshold:
                weak_proposals.append(data)

    print(f"Found {len(weak_proposals)} weak alignments out of total proposals.")
    
    # Sort by confidence ascending (weakest first)
    weak_proposals.sort(key=lambda x: x.get("confidence", 0.0))
    
    for idx, prop in enumerate(weak_proposals[:limit]):
        start_ms = prop.get("token_start_ms", 0)
        end_ms = prop.get("token_end_ms", 0)
        start_s = start_ms / 1000
        duration_s = (end_ms - start_ms) / 1000
        
        raw_text = " ".join(prop.get("raw_caption_words", []))
        canonical = " ".join(prop.get("canonical_words", []))
        sh_id = prop.get("candidate_shabad_id")
        confidence = prop.get("confidence", 0.0)
        
        sh_title = "Unknown Shabad"
        if sh_id in sggs_meta:
            sh_title = f"{sggs_meta[sh_id]['title']} (Ang {sggs_meta[sh_id]['ang']})"
            
        print(f"\n[{idx+1}] Confidence: {confidence:.2%}")
        print(f"    Time: {format_timestamp(start_ms)} to {format_timestamp(end_ms)} ({start_s}s - {end_ms/1000}s, duration: {duration_s:.1f}s)")
        print(f"    Raw Captions:   \"{raw_text}\"")
        print(f"    Aligned Target: \"{canonical}\" ({sh_title})")
        print(f"    FFmpeg slice command:")
        print(f"      ffmpeg -y -i data/phase1/youtube_caption_teacher/{video_id}/audio.mp3 -ss {start_s} -t {duration_s:.2f} -ac 1 -ar 16000 clip_{start_s:.1f}_{duration_s:.1f}.wav")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Diagnose weak alignments in caption-teacher output.")
    parser.add_argument("--video-id", type=str, default="4lXmx8P5r-Y", help="YouTube video ID to inspect")
    parser.add_argument("--threshold", type=float, default=0.70, help="Confidence threshold to flag as weak")
    parser.add_argument("--limit", type=int, default=10, help="Max number of weak spots to list")
    args = parser.parse_args()
    
    diagnose_weak_alignments(args.video_id, args.threshold, args.limit)
