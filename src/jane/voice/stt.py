from faster_whisper import WhisperModel

class STT:

    def __init__(self, lang= "ru", model_size= "small", device= "cuda", compute_type="float16"):
        self.model = WhisperModel(
                model_size,
                device= device,
                compute_type= compute_type,
                )
        self.lang = lang

    def transcribe(self, audio):
        segments, info = self.model.transcribe(
                audio,
                language= self.lang,
                beam_size= 5,
                best_of=5,
                temperature=0,
                vad_filter= False,
                condition_on_previous_text=False,
                )
        text =  " ".join(segment.text.strip() for segment in segments)
        return text
        
