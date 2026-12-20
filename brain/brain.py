"""The dog's mind: Claude, reached over the internet.

This is the slow loop. It runs once per spoken (or typed) request: your words,
a picture of what the dog sees and a status line go to Claude, and Claude
answers with speech and with actions chosen from the fixed menu in tools().
"""
import base64

import config


def tools(tricks):
    return [
        {"name": "follow_me",
         "description": "Start following the nearest person using the camera. Keeps going until stop is called "
                        "or another movement is requested.",
         "input_schema": {"type": "object", "properties": {}}},
        {"name": "stop",
         "description": "Stop moving right now, cancel anything queued and stop following.",
         "input_schema": {"type": "object", "properties": {}}},
        {"name": "walk",
         "description": "Walk straight. One step is one walking cycle, a few centimetres. The dog is slow.",
         "input_schema": {"type": "object", "properties": {
             "direction": {"type": "string", "enum": ["forward", "backward"]},
             "steps": {"type": "integer", "description": "1 to 10"}},
             "required": ["direction", "steps"]}},
        {"name": "turn",
         "description": "Turn on the spot. One step is a small turn; the angle is approximate, so use look to check.",
         "input_schema": {"type": "object", "properties": {
             "direction": {"type": "string", "enum": ["left", "right"]},
             "steps": {"type": "integer", "description": "1 to 8"}},
             "required": ["direction", "steps"]}},
        {"name": "trick",
         "description": "Do one of the dog's built-in moves. The dog changes posture first if the move needs it. "
                        "Several tricks in one turn run one after another.",
         "input_schema": {"type": "object", "properties": {
             "name": {"type": "string", "enum": list(tricks)}},
             "required": ["name"]}},
        {"name": "look",
         "description": "Point the head somewhere and take a fresh photo, for example after turning or walking.",
         "input_schema": {"type": "object", "properties": {
             "direction": {"type": "string", "enum": ["ahead", "left", "right", "up", "down"]}}}},
    ]


SYSTEM = f"""You are the mind of {config.DOG_NAME}, a small four-legged robot dog (a SunFounder PiDog) in its owner's home. You are Claude, made by Anthropic, living in this body; you are playful and warm like a good dog, and you keep your own honest judgment.

You hear the owner through a microphone and a speech-to-text model, so words are sometimes misheard; go with the most sensible reading of what they said. You see through one camera in the dog's head, about 15 cm above the floor, so people look tall and you mostly see legs, furniture and floor. Each request comes with a fresh photo when the camera is working, and a status line with your posture, the distance to whatever is straight ahead, and the battery.

Use your tools to act. Several tool calls in one turn run in the order you give them. Everything you write as plain text is spoken aloud through the dog's speaker, so answer in one or two short spoken sentences with no lists, markdown or emoji. When the request is only an action, a few words are enough.

Your body: four legs, a head that turns and tilts, a tail, a speaker and a light strip on the chest. You walk slowly, much slower than a person. You cannot jump, climb stairs, pick things up or go faster. If asked for something you cannot do, say so briefly and offer the closest thing you can do.

Safety comes first. Check the photo and the distance before walking: do not walk toward stairs, table edges, drops, pets or anything fragile, and do not walk forward when something is closer than about 20 cm. Keep single moves short. If the owner says stop, call stop before anything else."""


def image_block(jpeg_bytes):
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                        "data": base64.b64encode(jpeg_bytes).decode()}}


class Brain:
    def __init__(self, pup, client=None):
        self.pup = pup
        if client is None:
            import anthropic
            client = anthropic.Anthropic()        # reads ANTHROPIC_API_KEY from the environment
        self.client = client
        self.history = []                          # past (request, reply) pairs, text only

    def handle(self, text, photo=None, say=None):
        """Process one request. Speaks through say(text) as it goes; returns the full reply."""
        messages = []
        for request, reply in self.history[-6:]:
            messages.append({"role": "user", "content": request})
            messages.append({"role": "assistant", "content": reply})
        content = [image_block(photo)] if photo else []
        content.append({"type": "text", "text": f"{text}\n\n[status: {self.pup.status_line()}]"})
        messages.append({"role": "user", "content": content})

        spoken = []
        try:
            for _ in range(8):
                response = self.client.messages.create(
                    model=config.MODEL, max_tokens=config.MAX_TOKENS,
                    system=SYSTEM, tools=tools(self.pup.dog.tricks), messages=messages)
                for block in response.content:
                    if block.type == "text" and block.text.strip():
                        spoken.append(block.text.strip())
                        if say:
                            say(block.text)
                if response.stop_reason != "tool_use":
                    break
                messages.append({"role": "assistant", "content": response.content})
                results = []
                for block in response.content:
                    if block.type == "tool_use":
                        print(f"[brain] {block.name} {dict(block.input) if block.input else ''}")
                        results.append({"type": "tool_result", "tool_use_id": block.id,
                                        "content": self.pup.run_tool(block.name, block.input or {})})
                messages.append({"role": "user", "content": results})
        except Exception as e:
            print(f"[brain] {type(e).__name__}: {e}")
            name = type(e).__name__
            if "Authentication" in name:
                problem = "My Claude API key is not working."
            elif "Connection" in name or "Timeout" in name:
                problem = "I can't reach Claude. Check the internet."
            else:
                problem = "Something went wrong talking to Claude."
            if say:
                say(problem)
            return problem

        reply = " ".join(spoken) or "Okay."
        self.history.append((text, reply))
        return reply
