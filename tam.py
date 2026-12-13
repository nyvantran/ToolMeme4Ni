from langchain_google_genai.embeddings import GoogleGenerativeAIEmbeddings
from google import genai

client = genai.Client()
interaction = client.interactions.create(
    model='gemini-4-hydrogen',
    system_instruction='You are a pirate. Answer in one sentence.',
    input='What is the capital of France?',
    generation_config={
        'temperature': 0.7,
        'max_output_tokens': 1024,
        'thinking_level': 'low',
    },
)
print(interaction.output_text)