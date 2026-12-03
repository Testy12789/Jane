from silero_vad import load_silero_vad, get_speech_timestamps
import warnings

warnings.filterwarnings("ignore", category=FutureWarning)

class VoiceActiveVad:
    def __init__(self, config: dict) -> None:
        self.model = load_silero_vad()
        
        self.threshold = config["threshold"]
        self.min_speech_duration_ms = config["min_speech_duration_ms"]
        self.min_silence_duration_ms = config["min_silence_duration_ms"]
        self.speech_pad_ms = config["speech_pad_ms"]

    def detect(self, audio, sample_rate: int):
        return get_speech_timestamps(
            audio,
            self.model,
            sampling_rate=sample_rate,
            threshold=self.threshold,
            min_speech_duration_ms=self.min_speech_duration_ms,
            min_silence_duration_ms=self.min_silence_duration_ms,
            speech_pad_ms=self.speech_pad_ms,
            return_seconds=True,
        )

