import sys
import json
from pathlib import Path
from datetime import datetime, UTC
from difflib import SequenceMatcher

# Add src to python path
sys.path.append("/Users/yuvi/dev/khoji/src")
from khoji.gurmukhi_units import GurmukhiUnitRecord
from khoji.youtube_caption_teacher import _loose_gurmukhi_key

def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")

def _utc_now_compact() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")

def get_best_subspan_score(q_loose_words: list[str], r_loose_words: list[str]) -> float:
    if not q_loose_words or not r_loose_words:
        return 0.0
    
    q_len = len(q_loose_words)
    q_flat = "".join(q_loose_words)
    
    best_ratio = 0.0
    # Slide a window of size from q_len - 1 to q_len + 2
    min_size = max(1, q_len - 1)
    max_size = min(len(r_loose_words), q_len + 2)
    
    for size in range(min_size, max_size + 1):
        for start in range(len(r_loose_words) - size + 1):
            sub_span_flat = "".join(r_loose_words[start:start+size])
            ratio = SequenceMatcher(None, q_flat, sub_span_flat).ratio()
            if ratio > best_ratio:
                best_ratio = ratio
    return best_ratio

def main():
    video_id = "4lXmx8P5r-Y"
    transcriptions_file = Path("/Users/yuvi/dev/khoji/data/derived/slices/transcriptions.json")
    units_path = Path("/Users/yuvi/dev/khoji/data/derived/sggs_gurmukhi_units.jsonl")
    review_file = Path(f"/Users/yuvi/dev/khoji/data/phase1/recordings/{video_id}.caption_reviews.jsonl")
    metadata_file = Path("/Users/yuvi/dev/khoji/data/derived/slices/slices_metadata.json")
    
    if not transcriptions_file.exists():
        print(f"Transcriptions file {transcriptions_file} not found!")
        return 1
        
    with open(transcriptions_file, "r", encoding="utf-8") as f:
        transcriptions = json.load(f)
        
    with open(metadata_file, "r", encoding="utf-8") as f:
        metadata = json.load(f)
        
    print("Loading canonical records...")
    records = []
    with open(units_path, "r", encoding="utf-8") as f:
        for line in f:
            records.append(GurmukhiUnitRecord.from_mapping(json.loads(line)))
            
    # Index records
    metadata_by_clip = {Path(item["clip_path"]).name: item for item in metadata}
    
    print(f"Processing {len(transcriptions)} transcriptions...")
    for clip_name, heard_text in transcriptions.items():
        if not heard_text or heard_text.strip() == "":
            print(f"Skipping empty transcription for {clip_name}")
            continue
            
        item = metadata_by_clip.get(clip_name)
        if not item:
            print(f"Metadata not found for clip {clip_name}")
            continue
            
        proposal_id = item["proposal_id"]
        print(f"\nClip: {clip_name}")
        print(f"Heard: {heard_text}")
        
        # Find best matching record in the corpus
        best_record = None
        best_score = -1.0
        
        heard_words = heard_text.split()
        heard_loose_words = [_loose_gurmukhi_key(w) for w in heard_words if _loose_gurmukhi_key(w)]
        if not heard_loose_words:
            continue
            
        q_words_set = set(heard_loose_words)
        
        # Scrape all records for best match
        for r in records:
            r_loose_words = [_loose_gurmukhi_key(w) for w in r.word_units if _loose_gurmukhi_key(w)]
            r_words_set = set(r_loose_words)
            
            # Fast filter: must share at least one loose word key
            if not q_words_set.intersection(r_words_set):
                continue
                
            score = get_best_subspan_score(heard_loose_words, r_loose_words)
            if score > best_score:
                best_score = score
                best_record = r
                
        if best_record and best_score >= 0.80:
            print(f"Matched Line: {best_record.gurmukhi} (ID: {best_record.line_id}, Score: {best_score:.4f})")
            
            # Create review event
            event = {
                "review_id": f"{video_id}:{proposal_id}:{_utc_now_compact()}",
                "created_at": _utc_now_iso(),
                "recording_id": video_id,
                "proposal_id": proposal_id,
                "action": "correct",
                "note": "autonomously resolved by agent audio transcription",
                "video_id": video_id,
                "proposal_start_ms": item["start_ms"],
                "proposal_end_ms": item["end_ms"],
                "raw_caption_words": item["raw_caption_words"],
                "corrected_line_id": best_record.line_id,
                "corrected_shabad_id": best_record.shabad_id,
                "corrected_line_text": best_record.gurmukhi
            }
            
            # Append to reviews file
            review_file.parent.mkdir(parents=True, exist_ok=True)
            with open(review_file, "a", encoding="utf-8") as out:
                out.write(json.dumps(event, ensure_ascii=False, separators=(",", ":")))
                out.write("\n")
            print(f"Appended review to {review_file}")
        else:
            print(f"Could not find a high-confidence match for '{heard_text}' (best score: {best_score:.4f})")
            
    return 0

if __name__ == "__main__":
    sys.exit(main())
