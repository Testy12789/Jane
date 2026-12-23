from litellm import acompletion
from dotenv import load_dotenv
from pathlib import Path
import yaml

load_dotenv()

class LLManager:
    def __init__(self, model= "", system_prompt: str = "") -> None:
       self.config_path = Path(__file__).resolve().parent
        
       with open(self.config_path / "config.yaml", "r") as f:
           config = yaml.safe_load(f)

       self.model = model

       self.history = [
               {"role": "system", "content": system_prompt}
               ]

    async def generate(self, user_message: str):
            self.history.append({
                "role": "user",
                "content": user_message
                })

            try:
                responce = await acompletion(
                    model= self.model,
                    messages= self.history
                )

                answer = responce.choices[0].message.content

                self.history.append({
                        "role": "assistant",
                        "content": answer
                        })

                return answer

            except Exception:
                self.history.pop()
                raise

    def set_model(self, model: str):
        self.model = model

    def clear_history(self):
        system_message = self.history[0]
        self.history = [system_message]
