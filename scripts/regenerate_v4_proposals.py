import sys
import json
from pathlib import Path

# Add src to python path
sys.path.append("/Users/yuvi/dev/khoji/src")
from khoji.gurmukhi_units import GurmukhiUnitRecord
from khoji.canonical_graph import CanonicalGurmukhiIndex
from khoji.server import _load_or_build_caption_phrase_review_proposals

def main():
    video_id = "4lXmx8P5r-Y"
    dir_path = Path(f"/Users/yuvi/dev/khoji/data/phase1/youtube_caption_teacher/{video_id}")
    token_path = dir_path / "caption_tokens.jsonl"
    phrase_path = dir_path / "caption_phrase_proposals.v4.jsonl"
    units_path = Path("/Users/yuvi/dev/khoji/data/derived/sggs_gurmukhi_units.jsonl")
    
    print("Deleting old v4 proposals...")
    if phrase_path.exists():
        phrase_path.unlink()
        
    print("Loading canonical records...")
    records = []
    with open(units_path, "r", encoding="utf-8") as f:
        for line in f:
            records.append(GurmukhiUnitRecord.from_mapping(json.loads(line)))
            
    print(f"Loaded {len(records)} records. Building canonical index...")
    canonical_index = CanonicalGurmukhiIndex(records)
    
    print("Loading raw tokens...")
    raw_tokens = []
    with open(token_path, "r", encoding="utf-8") as f:
        for line in f:
            raw_tokens.append(json.loads(line))
            
    print("Regenerating caption phrase review proposals...")
    proposals = _load_or_build_caption_phrase_review_proposals(
        raw_tokens,
        canonical_index,
        phrase_path=phrase_path,
        token_path=token_path,
    )
    print(f"Successfully generated {len(proposals)} proposals and saved to {phrase_path}")

if __name__ == "__main__":
    main()
