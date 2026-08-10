import csv
from mistralai import Mistral
import dotenv
import time
import sys
from shared.prompts import get_design_rule_classification_prompt
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

csv.field_size_limit(min(sys.maxsize, 2147483647))

dotenv.load_dotenv()

MISTRAL_API_KEY = dotenv.get_key(dotenv.find_dotenv(), "MISTRAL_API_KEY")

client = Mistral(api_key=MISTRAL_API_KEY)

# INPUT_CSV = BASE_DIR / "../sampling/amostra_anotada.csv"   # arquivo de entrada
INPUT_CSV = BASE_DIR / "../sampling/enriched.csv"   # arquivo de entrada

OUTPUT_CSV = BASE_DIR / "classified_enriched_comments.csv"  # arquivo de saída

def classify_comment(comment):
    prompt = get_design_rule_classification_prompt(comment)

    try:
    
        response = client.chat.complete(
            model="mistral-small-latest",
            messages=[{"role": "user", "content": prompt}],
            temperature=0,
        )
        
        return response.choices[0].message.content.strip()
    except Exception as e:
        print(f"Erro ao processar comentário: {e}")
        return "Error"

# --- EXECUÇÃO ---
with open(INPUT_CSV, newline='', encoding='utf-8') as infile, \
     open(OUTPUT_CSV, "w", newline='', encoding='utf-8') as outfile:

    reader = csv.DictReader(infile)
    fieldnames = reader.fieldnames + ["is_design_restriction_2"]
    writer = csv.DictWriter(outfile, fieldnames=fieldnames)
    writer.writeheader()

    for row in reader:
        comment = row.get("comment_body", "")
        if not comment.strip():
            row["is_design_restriction_2"] = "Empty"
        else:
            label = classify_comment(comment)
            row["is_design_restriction_2"] = label
        writer.writerow(row)
        print(f"✓ Processado: {comment[:50]}... → {row['is_design_restriction_2']}")
        time.sleep(2)

print(f"\n✅ Classificação concluída! Resultados salvos em: {OUTPUT_CSV}")