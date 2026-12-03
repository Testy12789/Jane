from jane.voice.speech import Speeching
from stt import STT
from vad import VoiceActiveVad
from yaml import safe_load
from pathlib import Path

base_dir = Path(__file__).resolve().parent
recognized_text = []

with open(base_dir / "config.yaml", "r") as f:
    config = safe_load(f)

rate = config["audio"]["sample_rate"]

speech = Speeching(config["audio"], config["debug"])
myrecording = speech.get_speech(base_dir)

vad = VoiceActiveVad(config["vad"])

speech_timestamps = vad.detect(
    myrecording,
    rate
)

SpeachToText = STT(config["stt"]["lang"])
for timestamp in speech_timestamps:
    start = int(timestamp["start"] * rate)
    end = int(timestamp["end"] * rate)

    audio_segment = myrecording[start:end]

    text = SpeachToText.transcribe(audio_segment)

    if text:
        recognized_text.append(text)

print("Recognized:", " ".join(recognized_text))

print("Duration:", len(myrecording) / rate)
print("Peak:", abs(myrecording).max())
print("RMS:", (myrecording ** 2).mean() ** 0.5)
