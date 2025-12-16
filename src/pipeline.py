# -*- coding: utf-8 -*-
"""
SculptorPro - Master Pipeline
Orchestrates the entire video editing workflow from input to XML export.
"""

import os
import sys
from pathlib import Path
from typing import Dict, Tuple
from utils import load_config

# Import all pipeline modules
from audio_transcriber import transcribe_audio
from transcript_optimizer import optimize_transcript
from video_indexer import run_indexer
from frame_analyzer import analyze_frames
from frame_expander import expand_frame_analysis
from smart_matcher import create_edit_plan
from xml_exporter import export_to_premiere
from xml_gap_filler import fix_timeline_gaps


class PipelineStep:
    """Represents a single step in the pipeline"""
    
    def __init__(self, name: str, func, check_file: str, description: str):
        self.name = name
        self.func = func
        self.check_file = check_file
        self.description = description
    
    def is_complete(self, cache_dir: Path) -> bool:
        """Check if this step has already been completed"""
        if not self.check_file:
            return False
        return (cache_dir / self.check_file).exists()


class SculptorPipeline:
    """Main pipeline orchestrator"""
    
    def __init__(self):
        self.cfg = load_config()
        self.cache_dir = Path(self.cfg['paths']['cache_dir'])
        self.output_dir = Path(self.cfg['paths']['output_video']).parent
        
        # Define pipeline steps
        self.steps = [
            PipelineStep(
                name="Audio Transcription",
                func=self._run_transcription,
                check_file="transcript.json",
                description="Extract speech from voice.mp3 using Whisper"
            ),
            PipelineStep(
                name="Transcript Optimization",
                func=self._run_optimization,
                check_file="transcript_optimized.json",
                description="Split transcript by punctuation for dynamic cuts"
            ),
            PipelineStep(
                name="Video Indexing",
                func=self._run_indexing,
                check_file="scene_index.json",
                description="Detect scenes and create CLIP embeddings"
            ),
            PipelineStep(
                name="Frame Analysis",
                func=self._run_analysis,
                check_file="frame_analysis.json",
                description="Analyze frames with Gemini (characters, objects, mood)"
            ),
            PipelineStep(
                name="Frame Expansion",
                func=self._run_expansion,
                check_file="frame_analysis_expanded.json",
                description="Expand analysis to neighboring frames (3x coverage)"
            ),
            PipelineStep(
                name="Smart Matching",
                func=self._run_matching,
                check_file="edit_plan.json",
                description="Match phrases to frames using AI Director Agent"
            )
        ]
    
    def _run_transcription(self):
        """Step 1: Audio transcription"""
        print("\n" + "="*60)
        print("STEP 1: Audio Transcription")
        print("="*60)
        transcribe_audio()
    
    def _run_optimization(self):
        """Step 2: Transcript optimization"""
        print("\n" + "="*60)
        print("STEP 2: Transcript Optimization")
        print("="*60)
        optimize_transcript()
    
    def _run_indexing(self):
        """Step 3: Video indexing"""
        print("\n" + "="*60)
        print("STEP 3: Video Indexing")
        print("="*60)
        run_indexer()
    
    def _run_analysis(self):
        """Step 4: Frame analysis"""
        print("\n" + "="*60)
        print("STEP 4: Frame Analysis (Gemini)")
        print("="*60)
        analyze_frames()
    
    def _run_expansion(self):
        """Step 5: Frame expansion"""
        print("\n" + "="*60)
        print("STEP 5: Frame Expansion")
        print("="*60)
        expand_frame_analysis()
    
    def _run_matching(self):
        """Step 6: Smart matching"""
        print("\n" + "="*60)
        print("STEP 6: Smart Matching")
        print("="*60)
        create_edit_plan()
    
    def export_xml(self):
        """
        Export to Premiere Pro XML (separate function for UI button)
        
        Returns:
            bool: True if successful
        """
        print("\n" + "="*60)
        print("XML EXPORT")
        print("="*60)
        
        # Check if edit plan exists
        edit_plan_file = self.cache_dir / "edit_plan.json"
        if not edit_plan_file.exists():
            print("❌ Edit plan not found!")
            print("   Run the main pipeline first: python pipeline.py")
            return False
        
        try:
            # Step 1: Export XML
            print("\n📝 Generating XML...")
            export_to_premiere()
            
            # Step 2: Fill gaps
            print("\n🔧 Filling gaps...")
            xml_file = self.output_dir / "premiere_project.xml"
            if xml_file.exists():
                fix_timeline_gaps(str(xml_file))
            
            print("\n✅ XML export complete!")
            print(f"   📁 {xml_file}")
            
            return True
            
        except Exception as e:
            print(f"\n❌ XML export failed: {e}")
            return False
    
    def check_prerequisites(self) -> Tuple[bool, str]:
        """Check if all required input files exist"""
        video_path = self.cfg['paths']['input_video']
        audio_path = self.cfg['paths']['input_audio']
        
        if not os.path.exists(video_path):
            return False, f"Video file not found: {video_path}"
        
        if not os.path.exists(audio_path):
            return False, f"Audio file not found: {audio_path}"
        
        # Check for Gemini API key
        from dotenv import load_dotenv
        load_dotenv()
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            return False, "GEMINI_API_KEY not found in .env file"
        
        return True, "All prerequisites satisfied"
    
    def run(self, force: bool = False, start_from: int = 0):
        """
        Run the complete pipeline
        
        Args:
            force: Force re-run all steps (ignore cache)
            start_from: Start from step N (0-indexed)
        """
        print("\n" + "🎬"*30)
        print("SculptorPro - Master Pipeline")
        print("🎬"*30 + "\n")
        
        # Check prerequisites
        print("🔍 Checking prerequisites...")
        ok, message = self.check_prerequisites()
        
        if not ok:
            print(f"\n❌ {message}")
            print("\nPlease ensure:")
            print("  1. movie.mp4 exists in input/")
            print("  2. voice.mp3 exists in input/")
            print("  3. GEMINI_API_KEY is set in .env")
            return False
        
        print(f"✅ {message}\n")
        
        # Show pipeline overview
        print("📋 Pipeline Steps:\n")
        for i, step in enumerate(self.steps, 1):
            status = "✅ CACHED" if step.is_complete(self.cache_dir) and not force else "⏳ PENDING"
            if i - 1 < start_from:
                status = "⏭️ SKIPPED"
            print(f"   {i}. {step.name:30s} {status}")
            print(f"      └─ {step.description}")
        
        print("\n" + "-"*60)
        
        if not force:
            print("\n💡 Tip: Use --force to re-run all steps")
        
        input("\n⏯️  Press ENTER to start pipeline...\n")
        
        # Run pipeline
        completed = 0
        skipped = 0
        failed = []
        
        for i, step in enumerate(self.steps, 1):
            # Skip if requested
            if i - 1 < start_from:
                print(f"\n⏭️ Skipping: {step.name}")
                skipped += 1
                continue
            
            # Check if already completed
            if not force and step.is_complete(self.cache_dir):
                print(f"\n✅ Cached: {step.name}")
                print(f"   Output: {step.check_file}")
                skipped += 1
                continue
            
            # Run step
            try:
                step.func()
                completed += 1
                print(f"\n✅ Completed: {step.name}")
            except Exception as e:
                print(f"\n❌ Failed: {step.name}")
                print(f"   Error: {str(e)}")
                failed.append((step.name, str(e)))
                
                # Ask if should continue
                response = input("\n⚠️ Continue with next step? (y/n): ").strip().lower()
                if response != 'y':
                    print("\n🛑 Pipeline stopped by user")
                    break
        
        # Summary
        print("\n" + "="*60)
        print("PIPELINE SUMMARY")
        print("="*60)
        print(f"✅ Completed: {completed}")
        print(f"⏭️ Skipped: {skipped}")
        print(f"❌ Failed: {len(failed)}")
        
        if failed:
            print("\n❌ Failed steps:")
            for step_name, error in failed:
                print(f"   • {step_name}: {error}")
        
        if not failed:
            edit_plan_file = self.cache_dir / "edit_plan.json"
            print(f"\n🎉 Pipeline complete! Edit plan ready:")
            print(f"   📁 {edit_plan_file}")
            print(f"\n📌 Next step:")
            print(f"   Export to XML: pipeline.export_xml() or run:")
            print(f"   python pipeline.py --export-only")
        
        print("\n" + "🎬"*30 + "\n")
        
        return len(failed) == 0


def main():
    """Main entry point"""
    import argparse
    
    parser = argparse.ArgumentParser(
        description="SculptorPro - Automated Video Editing Pipeline",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python pipeline.py                    # Run full pipeline (use cache)
  python pipeline.py --force            # Re-run all steps
  python pipeline.py --start-from 4     # Start from step 5 (Frame Expansion)
  python pipeline.py --export-only      # Only export to XML (separate button)
        """
    )
    
    parser.add_argument(
        '--force',
        action='store_true',
        help='Force re-run all steps (ignore cache)'
    )
    
    parser.add_argument(
        '--start-from',
        type=int,
        default=0,
        help='Start from step N (0-indexed, 0 = first step)'
    )
    
    parser.add_argument(
        '--export-only',
        action='store_true',
        help='Only export to XML (skip pipeline)'
    )
    
    args = parser.parse_args()
    
    # Create pipeline
    pipeline = SculptorPipeline()
    
    # Export-only mode
    if args.export_only:
        print("\n🎬 Export-only mode\n")
        success = pipeline.export_xml()
        sys.exit(0 if success else 1)
    
    # Validate start_from
    if args.start_from < 0 or args.start_from > 5:
        print(f"❌ --start-from must be between 0 and 5")
        return
    
    # Run pipeline
    success = pipeline.run(force=args.force, start_from=args.start_from)
    
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()