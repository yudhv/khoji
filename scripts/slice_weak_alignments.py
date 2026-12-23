import sys
import json
import subprocess
from pathlib import Path

def load_reviews(review_path: Path) -> set[str]:
    if not review_path.exists():
        return set()
    reviewed = set()
    with open(review_path, "r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            data = json.loads(line)
            proposal_id = data.get("proposal_id")
            action = data.get("action")
            if proposal_id:
                if action == "unreview":
                    reviewed.discard(proposal_id)
                else:
                    reviewed.add(proposal_id)
    return reviewed

def main():
    video_id = "4lXmx8P5r-Y"
    threshold = 0.75
    
    proposals_file = Path(f"/Users/yuvi/dev/khoji/data/phase1/youtube_caption_teacher/{video_id}/caption_phrase_proposals.v4.jsonl")
    audio_file = Path(f"/Users/yuvi/dev/khoji/data/phase1/youtube_caption_teacher/{video_id}/audio.mp3")
    review_file = Path(f"/Users/yuvi/dev/khoji/data/phase1/recordings/{video_id}.caption_reviews.jsonl")
    
    output_dir = Path("/Users/yuvi/dev/khoji/data/derived/slices")
    output_dir.mkdir(parents=True, exist_ok=True)
    
    # Clean up old slices
    for f in output_dir.glob("clip_*.mp3"):
        f.unlink()
        
    reviewed_ids = load_reviews(review_file)
    print(f"Loaded {len(reviewed_ids)} already-reviewed proposals.")
    
    weak_proposals = []
    with open(proposals_file, "r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            p = json.loads(line)
            pid = p.get("proposal_id")
            conf = p.get("confidence", 0.0)
            if pid not in reviewed_ids and conf < threshold:
                weak_proposals.append(p)
                
    print(f"Found {len(weak_proposals)} unreviewed weak proposals (confidence < {threshold}).")
    
    # Let's sort them by confidence (lowest first) so we address the worst ones first, or limit to top 15 for a run
    weak_proposals.sort(key=lambda x: x.get("confidence", 0.0))
    selected_proposals = weak_proposals[:15]
    print(f"Selected {len(selected_proposals)} lowest-confidence proposals for transcription.")
    
    metadata = []
    for index, p in enumerate(selected_proposals):
        pid = p["proposal_id"]
        start_ms = p["token_start_ms"]
        end_ms = p["token_end_ms"]
        raw_words = p.get("raw_caption_words", [])
        
        start_s = start_ms / 1000.0
        duration_s = (end_ms - start_ms) / 1000.0
        
        clip_path = output_dir / f"clip_{index:03d}_{pid.replace(':', '_')}.mp3"
        
        cmd = [
            "ffmpeg", "-y", "-i", str(audio_file),
            "-ss", f"{start_s:.3f}", "-t", f"{duration_s:.3f}",
            "-ac", "1", "-ar", "16000", str(clip_path)
        ]
        
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        
        metadata.append({
            "proposal_id": pid,
            "clip_path": str(clip_path),
            "start_ms": start_ms,
            "end_ms": end_ms,
            "raw_caption_words": raw_words,
            "candidate_options": p.get("candidate_options", [])
        })
        
    metadata_path = output_dir / "slices_metadata.json"
    with open(metadata_path, "w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=2, ensure_ascii=False)
        
    print(f"Sliced audio and wrote metadata to {metadata_path}")

if __name__ == "__main__":
    main()
