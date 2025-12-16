# -*- coding: utf-8 -*-
"""
SculptorPro - Narrative-Aware Matcher v3.0

A human-like video editing matcher that prioritizes narrative continuity
over raw similarity. Thinks like a film editor, not a search engine.
"""

import os
import json
import numpy as np
from pathlib import Path
from typing import List, Dict, Optional, Tuple
from dataclasses import dataclass, asdict
from enum import Enum
from sentence_transformers import SentenceTransformer
from sklearn.metrics.pairwise import cosine_similarity
from dotenv import load_dotenv
import google.generativeai as genai
from tqdm import tqdm
from utils import load_config


# ============================================================================
# LAYER 1: NARRATIVE STATE
# ============================================================================

class NarrativeRole(Enum):
    """Role of phrase in narrative structure"""
    SETUP = "setup"              # Introducing new context
    CONTINUATION = "continuation"  # Following previous thought
    TURN = "turn"                # Changing direction
    EMPHASIS = "emphasis"        # Reinforcing point
    RESOLUTION = "resolution"    # Concluding sequence


class EmotionalTension(Enum):
    """Emotional intensity level"""
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class AbstractionLevel(Enum):
    """How literal vs abstract the phrase is"""
    LITERAL = "literal"        # Direct depiction needed
    REFLECTIVE = "reflective"  # Can be metaphorical
    ANALYTICAL = "analytical"  # Abstract, needs visual support


@dataclass
class NarrativeState:
    """Understanding of current phrase's narrative context"""
    phrase_index: int
    narrative_subject: str           # Who/what this is about
    narrative_role: NarrativeRole
    emotional_tension: EmotionalTension
    abstraction_level: AbstractionLevel
    previous_subject: Optional[str] = None
    next_subject: Optional[str] = None
    is_peak_moment: bool = False     # Climactic phrase


# ============================================================================
# LAYER 2: VISUAL STRATEGY
# ============================================================================

class VisualStrategy(Enum):
    """Editorial decision for how to approach this phrase"""
    MAINTAIN_FOCUS = "maintain_focus"        # Keep showing same subject
    CONTRAST_SUBJECT = "contrast_subject"    # Show reaction/alternative
    HOLD_SCENE = "hold_scene"                # Stay in same visual space
    ESCALATE = "escalate"                    # Stronger visual
    DE_ESCALATE = "de_escalate"              # Visual silence
    TRANSITION = "transition"                # Prepare for change
    ESTABLISH = "establish"                  # Show new context clearly


@dataclass
class VisualDecision:
    """Strategic decision for visual approach"""
    strategy: VisualStrategy
    allow_mismatch: bool = False  # Can choose non-literal match
    prefer_continuity: bool = True
    reserve_strong: bool = False  # Save visually powerful scenes
    reasoning: str = ""


# ============================================================================
# LAYER 3: CANDIDATE SCORING
# ============================================================================

@dataclass
class CandidateScore:
    """Multi-dimensional evaluation of a candidate scene"""
    scene_id: int
    
    # Core dimensions
    narrative_alignment: float  # 0-1: matches subject/role
    visual_continuity: float    # 0-1: flows from previous
    emotional_continuity: float # 0-1: mood consistency
    freshness: float           # 0-1: usage/cooldown penalty
    strategic_fit: float       # 0-1: supports visual strategy
    
    # Composite
    total_score: float = 0.0
    
    def calculate_total(self, weights: Dict[str, float]) -> float:
        """Calculate weighted total score"""
        self.total_score = (
            self.narrative_alignment * weights.get('narrative', 0.3) +
            self.visual_continuity * weights.get('continuity', 0.25) +
            self.emotional_continuity * weights.get('emotion', 0.2) +
            self.freshness * weights.get('freshness', 0.15) +
            self.strategic_fit * weights.get('strategy', 0.1)
        )
        return self.total_score


# ============================================================================
# LAYER 4: TEMPORAL AWARENESS
# ============================================================================

@dataclass
class TemporalMemory:
    """Tracks visual history and momentum"""
    last_scene_id: Optional[int] = None
    last_subject: Optional[str] = None
    last_location: Optional[str] = None
    last_scale: Optional[str] = None  # close/medium/wide
    scene_momentum: int = 0  # How long in current visual state
    
    # Scene usage tracking
    scene_usage: Dict[int, int] = None
    scene_last_used: Dict[int, int] = None
    
    # Reserved scenes for peaks
    reserved_scenes: List[int] = None
    strong_scenes_burned: int = 0
    
    def __post_init__(self):
        if self.scene_usage is None:
            self.scene_usage = {}
        if self.scene_last_used is None:
            self.scene_last_used = {}
        if self.reserved_scenes is None:
            self.reserved_scenes = []
    
    def update(self, scene_id: int, subject: str, location: str, phrase_idx: int):
        """Update memory after choosing a scene"""
        is_same_visual_state = (
            scene_id == self.last_scene_id or
            (subject == self.last_subject and location == self.last_location)
        )
        
        if is_same_visual_state:
            self.scene_momentum += 1
        else:
            self.scene_momentum = 1
        
        self.last_scene_id = scene_id
        self.last_subject = subject
        self.last_location = location
        
        # Track usage
        self.scene_usage[scene_id] = self.scene_usage.get(scene_id, 0) + 1
        self.scene_last_used[scene_id] = phrase_idx
    
    def get_cooldown_penalty(self, scene_id: int, current_idx: int, 
                            cooldown_period: int = 20) -> float:
        """Calculate freshness penalty (0=unusable, 1=fresh)"""
        if scene_id not in self.scene_last_used:
            return 1.0
        
        phrases_since = current_idx - self.scene_last_used[scene_id]
        
        if phrases_since < cooldown_period:
            return phrases_since / cooldown_period
        return 1.0


# ============================================================================
# NARRATIVE ANALYZER: Derives narrative state from transcript
# ============================================================================

class NarrativeAnalyzer:
    """Analyzes transcript to derive narrative states"""
    
    def __init__(self, gemini_model, phrases: List[Dict]):
        self.model = gemini_model
        self.phrases = phrases
        self.states_cache = {}
    
    def analyze_window(self, start_idx: int, window_size: int = 5) -> List[NarrativeState]:
        """Analyze a window of phrases for narrative context"""
        
        # Get context
        end_idx = min(start_idx + window_size, len(self.phrases))
        context_phrases = self.phrases[max(0, start_idx-2):end_idx+2]
        
        # Build prompt
        prompt = self._build_narrative_prompt(context_phrases, start_idx)
        
        try:
            response = self.model.generate_content(prompt)
            response_text = response.text.strip()
            
            # Clean markdown
            if response_text.startswith("```json"):
                response_text = response_text[7:]
            if response_text.startswith("```"):
                response_text = response_text[3:]
            if response_text.endswith("```"):
                response_text = response_text[:-3]
            response_text = response_text.strip()
            
            states_data = json.loads(response_text)
            
            if not isinstance(states_data, list):
                states_data = [states_data]
            
            # Parse into NarrativeState objects
            states = []
            for i, data in enumerate(states_data):
                state = NarrativeState(
                    phrase_index=start_idx + i,
                    narrative_subject=data.get('subject', 'unknown'),
                    narrative_role=NarrativeRole(data.get('role', 'continuation')),
                    emotional_tension=EmotionalTension(data.get('tension', 'medium')),
                    abstraction_level=AbstractionLevel(data.get('abstraction', 'literal')),
                    previous_subject=data.get('previous_subject'),
                    next_subject=data.get('next_subject'),
                    is_peak_moment=data.get('is_peak', False)
                )
                states.append(state)
            
            return states
            
        except Exception as e:
            print(f"⚠️ Narrative analysis failed at {start_idx}: {e}")
            return self._create_fallback_states(start_idx, window_size)
    
    def _build_narrative_prompt(self, phrases: List[Dict], start_idx: int) -> str:
        """Build prompt for narrative analysis"""
        
        prompt = """You are a narrative analyst for a video essay editor.

Analyze these transcript phrases and extract their NARRATIVE CONTEXT (not visual needs).

PHRASES:
"""
        for i, phrase in enumerate(phrases):
            prompt += f"{i+1}. \"{phrase['text']}\"\n"
        
        prompt += """

For EACH phrase, return JSON with:
{
  "subject": "Who/what this phrase is ABOUT (not who to show)",
  "role": "setup | continuation | turn | emphasis | resolution",
  "tension": "low | medium | high",
  "abstraction": "literal | reflective | analytical",
  "previous_subject": "Subject of previous phrase (if applicable)",
  "next_subject": "Subject of next phrase (if applicable)", 
  "is_peak": true/false (is this a climactic moment?)
}

RULES:
- "subject" = narrative subject (e.g., "Mikael's investigation", "Lisbeth's skills")
- "role" = how this phrase functions in the argument flow
- "tension" = emotional intensity, NOT visual intensity
- "abstraction" = how literal the phrase is (literal facts vs. reflections)
- "is_peak" = true only for rare climactic moments

Return as JSON array: [object1, object2, ...]
NO markdown, ONLY valid JSON.
"""
        return prompt
    
    def _create_fallback_states(self, start_idx: int, window_size: int) -> List[NarrativeState]:
        """Fallback when Gemini fails"""
        states = []
        for i in range(window_size):
            if start_idx + i >= len(self.phrases):
                break
            states.append(NarrativeState(
                phrase_index=start_idx + i,
                narrative_subject="unknown",
                narrative_role=NarrativeRole.CONTINUATION,
                emotional_tension=EmotionalTension.MEDIUM,
                abstraction_level=AbstractionLevel.LITERAL
            ))
        return states


# ============================================================================
# VISUAL STRATEGIST: Decides editorial approach
# ============================================================================

class VisualStrategist:
    """Decides visual strategy based on narrative state and memory"""
    
    def __init__(self, memory: TemporalMemory):
        self.memory = memory
    
    def decide_strategy(self, state: NarrativeState, 
                       lookahead: List[NarrativeState]) -> VisualDecision:
        """Decide visual strategy for this phrase"""
        
        # Analyze lookahead for upcoming changes
        upcoming_subject_change = self._detect_subject_change(state, lookahead)
        upcoming_peak = self._detect_upcoming_peak(lookahead)
        
        # Rule 1: Peak moments get ESCALATE or ESTABLISH
        if state.is_peak_moment:
            return VisualDecision(
                strategy=VisualStrategy.ESCALATE,
                allow_mismatch=False,
                prefer_continuity=False,
                reserve_strong=False,
                reasoning="Peak moment - use strong visual"
            )
        
        # Rule 2: Preparing for peak - DE_ESCALATE or HOLD
        if upcoming_peak:
            return VisualDecision(
                strategy=VisualStrategy.DE_ESCALATE,
                allow_mismatch=True,
                prefer_continuity=True,
                reserve_strong=True,
                reasoning="Upcoming peak - conserve visuals"
            )
        
        # Rule 3: Subject change coming - TRANSITION
        if upcoming_subject_change:
            return VisualDecision(
                strategy=VisualStrategy.TRANSITION,
                allow_mismatch=True,
                prefer_continuity=False,
                reserve_strong=False,
                reasoning="Preparing for subject change"
            )
        
        # Rule 4: New subject starting - ESTABLISH
        if state.narrative_role == NarrativeRole.SETUP:
            return VisualDecision(
                strategy=VisualStrategy.ESTABLISH,
                allow_mismatch=False,
                prefer_continuity=False,
                reserve_strong=False,
                reasoning="Establishing new context"
            )
        
        # Rule 5: High momentum - HOLD_SCENE
        if self.memory.scene_momentum >= 3:
            return VisualDecision(
                strategy=VisualStrategy.HOLD_SCENE,
                allow_mismatch=True,
                prefer_continuity=True,
                reserve_strong=False,
                reasoning=f"Momentum={self.memory.scene_momentum} - hold scene"
            )
        
        # Rule 6: Abstract/reflective - allow CONTRAST
        if state.abstraction_level in [AbstractionLevel.REFLECTIVE, AbstractionLevel.ANALYTICAL]:
            return VisualDecision(
                strategy=VisualStrategy.CONTRAST_SUBJECT,
                allow_mismatch=True,
                prefer_continuity=False,
                reserve_strong=False,
                reasoning="Abstract content - can use metaphorical visual"
            )
        
        # Rule 7: Continuation - MAINTAIN_FOCUS
        if state.narrative_role == NarrativeRole.CONTINUATION:
            return VisualDecision(
                strategy=VisualStrategy.MAINTAIN_FOCUS,
                allow_mismatch=False,
                prefer_continuity=True,
                reserve_strong=False,
                reasoning="Continuing same subject"
            )
        
        # Default: MAINTAIN_FOCUS with flexibility
        return VisualDecision(
            strategy=VisualStrategy.MAINTAIN_FOCUS,
            allow_mismatch=True,
            prefer_continuity=True,
            reserve_strong=False,
            reasoning="Default - maintain focus with flexibility"
        )
    
    def _detect_subject_change(self, current: NarrativeState, 
                              lookahead: List[NarrativeState]) -> bool:
        """Detect if subject will change soon"""
        if not lookahead:
            return False
        
        for future in lookahead[:3]:  # Check next 3 phrases
            if future.narrative_subject != current.narrative_subject:
                return True
        return False
    
    def _detect_upcoming_peak(self, lookahead: List[NarrativeState]) -> bool:
        """Detect if a peak moment is coming"""
        for future in lookahead[:5]:
            if future.is_peak_moment:
                return True
        return False


# ============================================================================
# SCENE EVALUATOR: Scores candidates across all dimensions
# ============================================================================

class SceneEvaluator:
    """Evaluates candidate scenes across multiple dimensions"""
    
    def __init__(self, frame_analyses: List[Dict], scene_index: List[Dict],
                 clip_embeddings: np.ndarray, clip_model: SentenceTransformer,
                 memory: TemporalMemory):
        self.frame_analyses = frame_analyses
        self.scene_index = scene_index
        self.clip_embeddings = clip_embeddings
        self.clip_model = clip_model
        self.memory = memory
        
        # Create analysis map
        self.analysis_map = {}
        for frame in frame_analyses:
            if 'error' not in frame:
                self.analysis_map[frame['scene_id']] = frame
    
    def evaluate_candidate(self, scene_id: int, phrase: Dict, 
                          state: NarrativeState, decision: VisualDecision,
                          phrase_idx: int) -> CandidateScore:
        """Evaluate a single candidate scene"""
        
        score = CandidateScore(scene_id=scene_id)
        
        # Dimension 1: Narrative Alignment
        score.narrative_alignment = self._score_narrative_alignment(
            scene_id, state
        )
        
        # Dimension 2: Visual Continuity
        score.visual_continuity = self._score_visual_continuity(
            scene_id, decision
        )
        
        # Dimension 3: Emotional Continuity
        score.emotional_continuity = self._score_emotional_continuity(
            scene_id, state
        )
        
        # Dimension 4: Freshness
        score.freshness = self.memory.get_cooldown_penalty(scene_id, phrase_idx)
        
        # Dimension 5: Strategic Fit
        score.strategic_fit = self._score_strategic_fit(
            scene_id, decision
        )
        
        return score
    
    def _score_narrative_alignment(self, scene_id: int, 
                                   state: NarrativeState) -> float:
        """How well scene matches narrative subject"""
        if scene_id not in self.analysis_map:
            return 0.5  # Neutral for unanalyzed scenes
        
        frame = self.analysis_map[scene_id]
        subject = state.narrative_subject.lower()
        
        # Check character match
        frame_chars = ' '.join(frame.get('characters', [])).lower()
        
        subject_parts = subject.split()
        matches = sum(1 for part in subject_parts if len(part) > 2 and part in frame_chars)
        
        if matches > 0:
            return min(1.0, matches / len(subject_parts))
        
        return 0.3  # Low but non-zero for no match
    
    def _score_visual_continuity(self, scene_id: int, 
                                 decision: VisualDecision) -> float:
        """How well scene flows from previous"""
        if not decision.prefer_continuity:
            return 0.7  # Neutral when continuity not preferred
        
        if scene_id not in self.analysis_map:
            return 0.5
        
        frame = self.analysis_map[scene_id]
        score = 0.5
        
        # Same subject bonus
        frame_chars = ' '.join(frame.get('characters', [])).lower()
        if self.memory.last_subject and self.memory.last_subject.lower() in frame_chars:
            score += 0.3
        
        # Same location bonus
        if self.memory.last_location and frame.get('setting') == self.memory.last_location:
            score += 0.2
        
        return min(1.0, score)
    
    def _score_emotional_continuity(self, scene_id: int, 
                                    state: NarrativeState) -> float:
        """How well scene matches emotional tone"""
        if scene_id not in self.analysis_map:
            return 0.5
        
        frame = self.analysis_map[scene_id]
        
        # Map tension to mood keywords
        tension_moods = {
            EmotionalTension.LOW: ['calm', 'neutral', 'peaceful'],
            EmotionalTension.MEDIUM: ['focused', 'serious', 'contemplative'],
            EmotionalTension.HIGH: ['tense', 'intense', 'dramatic', 'dark']
        }
        
        expected_moods = tension_moods.get(state.emotional_tension, [])
        frame_moods = [m.lower() for m in frame.get('mood', [])]
        
        matches = sum(1 for mood in expected_moods if mood in frame_moods)
        
        if matches > 0:
            return min(1.0, 0.5 + matches * 0.25)
        
        return 0.5
    
    def _score_strategic_fit(self, scene_id: int, 
                            decision: VisualDecision) -> float:
        """How well scene supports visual strategy"""
        if scene_id not in self.analysis_map:
            return 0.5
        
        frame = self.analysis_map[scene_id]
        strategy = decision.strategy
        
        # HOLD_SCENE: prefer same location
        if strategy == VisualStrategy.HOLD_SCENE:
            if frame.get('setting') == self.memory.last_location:
                return 1.0
            return 0.3
        
        # CONTRAST_SUBJECT: prefer different subject
        if strategy == VisualStrategy.CONTRAST_SUBJECT:
            frame_chars = ' '.join(frame.get('characters', [])).lower()
            if self.memory.last_subject and self.memory.last_subject.lower() not in frame_chars:
                return 0.9
            return 0.4
        
        # ESCALATE: prefer intense visuals
        if strategy == VisualStrategy.ESCALATE:
            frame_moods = [m.lower() for m in frame.get('mood', [])]
            if any(m in frame_moods for m in ['intense', 'dramatic', 'tense', 'dark']):
                return 1.0
            return 0.5
        
        # DE_ESCALATE: prefer calm visuals
        if strategy == VisualStrategy.DE_ESCALATE:
            frame_moods = [m.lower() for m in frame.get('mood', [])]
            if any(m in frame_moods for m in ['calm', 'neutral', 'peaceful']):
                return 1.0
            return 0.5
        
        return 0.7  # Neutral for other strategies


# ============================================================================
# NARRATIVE MATCHER: Main orchestrator
# ============================================================================

class NarrativeMatcher:
    """Human-like video matcher with narrative awareness"""
    
    def __init__(self, config: Dict, phrases: List[Dict], 
                 frame_analyses: List[Dict], scene_index: List[Dict],
                 clip_embeddings: np.ndarray, gemini_model, clip_model):
        self.config = config
        self.phrases = phrases
        self.frame_analyses = frame_analyses
        self.scene_index = scene_index
        self.clip_embeddings = clip_embeddings
        
        # Initialize components
        self.memory = TemporalMemory()
        self.narrative_analyzer = NarrativeAnalyzer(gemini_model, phrases)
        self.strategist = VisualStrategist(self.memory)
        self.evaluator = SceneEvaluator(
            frame_analyses, scene_index, clip_embeddings, 
            clip_model, self.memory
        )
        
        # Scoring weights
        self.weights = {
            'narrative': 0.30,
            'continuity': 0.25,
            'emotion': 0.20,
            'freshness': 0.15,
            'strategy': 0.10
        }
    
    def match_all(self) -> List[Dict]:
        """Match all phrases to scenes"""
        print("\n🎭 Analyzing narrative structure...")
        
        # Pre-analyze all narrative states
        all_states = []
        window_size = 5
        
        for i in tqdm(range(0, len(self.phrases), window_size), desc="Narrative analysis"):
            states = self.narrative_analyzer.analyze_window(i, window_size)
            all_states.extend(states)
        
        # Ensure we have state for every phrase
        while len(all_states) < len(self.phrases):
            all_states.append(NarrativeState(
                phrase_index=len(all_states),
                narrative_subject="unknown",
                narrative_role=NarrativeRole.CONTINUATION,
                emotional_tension=EmotionalTension.MEDIUM,
                abstraction_level=AbstractionLevel.LITERAL
            ))
        
        print(f"✅ Analyzed {len(all_states)} narrative states\n")
        
        # Match each phrase
        print("🎬 Matching frames with narrative awareness...")
        edit_plan = []
        
        for i, (phrase, state) in enumerate(tqdm(list(zip(self.phrases, all_states)), desc="Frame matching")):
            # Get lookahead
            lookahead = all_states[i+1:i+8] if i+1 < len(all_states) else []
            
            # Decide strategy
            decision = self.strategist.decide_strategy(state, lookahead)
            
            # Find best scene
            scene_id, confidence = self._find_best_scene(phrase, state, decision, i)
            
            # Update memory
            if scene_id is not None and scene_id in self.evaluator.analysis_map:
                frame = self.evaluator.analysis_map[scene_id]
                self.memory.update(
                    scene_id, 
                    state.narrative_subject,
                    frame.get('setting', 'unknown'),
                    i
                )
            
            # Build edit item
            edit_plan.append({
                "phrase": phrase['text'],
                "start": phrase['start'],
                "end": phrase['end'],
                "duration": phrase['end'] - phrase['start'],
                "scene_id": scene_id,
                "narrative_state": asdict(state),
                "visual_strategy": decision.strategy.value,
                "confidence": confidence,
                "reasoning": decision.reasoning
            })
        
        return edit_plan
    
    def _find_best_scene(self, phrase: Dict, state: NarrativeState,
                        decision: VisualDecision, phrase_idx: int) -> Tuple[Optional[int], str]:
        """Find best matching scene for this phrase"""
        
        # Strategy: HOLD_SCENE - try to keep last scene if possible
        if decision.strategy == VisualStrategy.HOLD_SCENE and self.memory.last_scene_id:
            if self._is_scene_acceptable(self.memory.last_scene_id, phrase_idx):
                return self.memory.last_scene_id, "high"
        
        # Get all candidate scenes
        candidate_ids = list(range(len(self.scene_index)))
        
        # Evaluate all candidates
        scored_candidates = []
        for scene_id in candidate_ids:
            if not self._is_scene_acceptable(scene_id, phrase_idx):
                continue
            
            score_obj = self.evaluator.evaluate_candidate(
                scene_id, phrase, state, decision, phrase_idx
            )
            score_obj.calculate_total(self.weights)
            scored_candidates.append(score_obj)
        
        if not scored_candidates:
            # Fallback: use last scene or first available
            if self.memory.last_scene_id:
                return self.memory.last_scene_id, "low"
            return 0, "low"
        
        # Sort by total score
        scored_candidates.sort(key=lambda x: x.total_score, reverse=True)
        best = scored_candidates[0]
        
        # Determine confidence
        if best.total_score > 0.7:
            confidence = "high"
        elif best.total_score > 0.5:
            confidence = "medium"
        else:
            confidence = "low"
        
        return best.scene_id, confidence
    
    def _is_scene_acceptable(self, scene_id: int, current_idx: int) -> bool:
        """Check if scene passes basic usage constraints"""
        # No consecutive repeats
        if scene_id == self.memory.last_scene_id:
            return False
        
        # Max usage limit
        if self.memory.scene_usage.get(scene_id, 0) >= 3:
            return False
        
        # Cooldown check
        if self.memory.get_cooldown_penalty(scene_id, current_idx, 20) < 0.5:
            return False
        
        return True


# ============================================================================
# MAIN PIPELINE
# ============================================================================

def create_edit_plan():
    """Main function: Create edit plan with narrative awareness"""
    cfg = load_config()
    cache_dir = Path(cfg['paths']['cache_dir'])
    output_file = cache_dir / "edit_plan.json"
    
    print("🎬 SculptorPro - Narrative Matcher v3.0\n")
    print("="*60)
    
    # Load data
    print("📂 Loading data...")
    
    # Transcript
    transcript_file = cache_dir / "transcript_optimized.json"
    with open(transcript_file, 'r', encoding='utf-8') as f:
        phrases = json.load(f)
    
    # Frame analyses
    expanded_file = cache_dir / "frame_analysis_expanded.json"
    analysis_file = cache_dir / "frame_analysis.json"
    
    if expanded_file.exists():
        with open(expanded_file, 'r', encoding='utf-8') as f:
            frame_analyses = json.load(f)
    else:
        with open(analysis_file, 'r', encoding='utf-8') as f:
            frame_analyses = json.load(f)
    
    # Scene index
    index_file = cache_dir / "scene_index.json"
    with open(index_file, 'r', encoding='utf-8') as f:
        scene_index = json.load(f)
    
    # CLIP embeddings
    embeddings_file = cache_dir / "embeddings.npy"
    clip_embeddings = np.load(embeddings_file)
    
    print(f"   ✅ Phrases: {len(phrases)}")
    print(f"   ✅ Frame analyses: {len(frame_analyses)}")
    print(f"   ✅ Scenes: {len(scene_index)}")
    print(f"   ✅ CLIP embeddings: {clip_embeddings.shape}")
    
    # Initialize Gemini
    load_dotenv()
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY not found in .env")
    
    genai.configure(api_key=api_key)
    gemini_model = genai.GenerativeModel('gemini-2.0-flash')
    
    # Initialize CLIP model
    print("\n🧠 Loading CLIP model...")
    device = cfg['models']['device']
    clip_model_name = cfg['models']['clip_model']
    clip_model = SentenceTransformer(clip_model_name, device=device)
    
    # Create matcher
    matcher = NarrativeMatcher(
        cfg, phrases, frame_analyses, scene_index,
        clip_embeddings, gemini_model, clip_model
    )
    
    # Match all phrases
    edit_plan = matcher.match_all()

    # Match all phrases
    edit_plan = matcher.match_all()
    
    # Save edit plan
    print(f"\n💾 Saving edit plan...")
    with open(output_file, 'w', encoding='utf-8') as f:
        json.dump(edit_plan, f, ensure_ascii=False, indent=2)
    
    print(f"✅ Edit plan saved: {output_file}")
    
    # Statistics
    print(f"\n📈 Statistics:")
    print(f"   Total phrases: {len(edit_plan)}")
    
    unique_scenes = len(matcher.memory.scene_usage)
    max_usage = max(matcher.memory.scene_usage.values()) if matcher.memory.scene_usage else 0
    
    print(f"   Unique scenes used: {unique_scenes}")
    print(f"   Max scene repetition: {max_usage}x")
    
    # Confidence distribution
    confidence_counts = {"high": 0, "medium": 0, "low": 0}
    for item in edit_plan:
        confidence_counts[item['confidence']] += 1
    
    print(f"\n   Confidence distribution:")
    print(f"      High: {confidence_counts['high']}")
    print(f"      Medium: {confidence_counts['medium']}")
    print(f"      Low: {confidence_counts['low']}")
    
    # Strategy distribution
    strategy_counts = {}
    for item in edit_plan:
        strategy = item['visual_strategy']
        strategy_counts[strategy] = strategy_counts.get(strategy, 0) + 1
    
    print(f"\n   Visual strategies used:")
    for strategy, count in sorted(strategy_counts.items(), key=lambda x: x[1], reverse=True):
        print(f"      {strategy}: {count}")
    
    # Cooldown compliance
    cooldown_violations = 0
    for i in range(len(edit_plan)):
        scene_id = edit_plan[i]['scene_id']
        if scene_id is None:
            continue
        
        for j in range(i + 1, min(i + 21, len(edit_plan))):
            if edit_plan[j]['scene_id'] == scene_id:
                cooldown_violations += 1
                break
    
    print(f"\n   Cooldown period: 20 phrases")
    print(f"   Cooldown violations: {cooldown_violations}")
    
    # Average scene momentum
    momentum_values = []
    current_momentum = 1
    last_scene = None
    
    for item in edit_plan:
        scene_id = item['scene_id']
        if scene_id == last_scene:
            current_momentum += 1
        else:
            if last_scene is not None:
                momentum_values.append(current_momentum)
            current_momentum = 1
            last_scene = scene_id
    
    if momentum_values:
        avg_momentum = sum(momentum_values) / len(momentum_values)
        max_momentum = max(momentum_values)
        print(f"\n   Scene momentum:")
        print(f"      Average hold: {avg_momentum:.1f} phrases")
        print(f"      Max hold: {max_momentum} phrases")
    
    # Show example
    print(f"\n📝 Example matches (first 5):")
    for i, item in enumerate(edit_plan[:5]):
        state = item['narrative_state']
        print(f"\n   [{i+1}] \"{item['phrase'][:60]}...\"")
        print(f"       Scene: {item['scene_id']}")
        print(f"       Strategy: {item['visual_strategy']}")
        print(f"       Subject: {state['narrative_subject']}")
        print(f"       Tension: {state['emotional_tension']}")
        print(f"       Confidence: {item['confidence']}")
        print(f"       Reasoning: {item['reasoning']}")
    
    print("\n" + "="*60)
    print("🎉 Narrative matching complete!")
    print("\n💡 Next step: Export to XML")
    print("   python src/xml_exporter.py")


if __name__ == "__main__":
    create_edit_plan()