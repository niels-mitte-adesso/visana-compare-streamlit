import base64
import json
import os
import tempfile

import requests
import streamlit as st
from dotenv import load_dotenv
from openai import AzureOpenAI

load_dotenv()  # Load environment variables from .env file

client = AzureOpenAI(api_version="2024-12-01-preview")


def analyze_pdf_with_doc_intelligence(pdf_path, endpoint, api_key):
    # Read and encode the PDF file
    with open(pdf_path, "rb") as file:
        base64_encoded_pdf = base64.b64encode(file.read()).decode()

    # Prepare the request
    data = {"base64Source": base64_encoded_pdf}
    headers = {"Content-Type": "application/json", "Ocp-Apim-Subscription-Key": api_key}

    url = (
        f"{endpoint}/documentintelligence/documentModels/prebuilt-layout:analyze"
        "?api-version=2024-11-30&outputContentFormat=markdown"
    )

    # Initial POST request
    response = requests.post(url, headers=headers, data=json.dumps(data))
    response.raise_for_status()

    # Get the operation location from the response header
    operation_location = response.headers.get("Operation-Location")
    if not operation_location:
        raise Exception("No Operation-Location header in response")

    # Poll the operation until complete
    import time

    while True:
        result_response = requests.get(
            operation_location, headers={"Ocp-Apim-Subscription-Key": api_key}
        )
        result_response.raise_for_status()
        result = result_response.json()

        status = result.get("status")
        if status == "succeeded":
            return result.get("analyzeResult")
        elif status == "failed":
            raise Exception(f"Analysis failed: {result}")

        # Wait before polling again
        time.sleep(2)


def compare_insurance_documents(doc1_text, doc2_text, model="your-deployment-name"):
    prompt = f"""Vergleiche folgende 2 AVBs für Kapitelversicherung / Lebensversicherung:

AVB 1:
{doc1_text}

AVB 2:
{doc2_text}

Gib die Unterschiede im folgenden JSON-Format aus:
{{
  "differences": [
    {{"attribute": "...", "values": ["...", "..."]}}
  ],
  "insurers": ["Versicherer 1", "Versicherer 2"]
}}
Die Werte in 'values' sollen immer der Reihenfolge der AVBs entsprechen.
"""

    response = client.chat.completions.create(
        model=model, messages=[{"role": "user", "content": prompt}]
    )
    return response.choices[0].message.content


def main():
    st.set_page_config(layout="wide")
    st.title("AVB-Vergleich")

    col1, col2 = st.columns(2)

    with col1:
        uploaded_file1 = st.file_uploader("Versicherung 1 (PDF)", type="pdf")

    with col2:
        uploaded_file2 = st.file_uploader("Versicherung 2 (PDF)", type="pdf")

    if uploaded_file1 and uploaded_file2:
        if st.button("Vergleichen"):
            with st.spinner("Analysiere und vergleiche Dokumente..."):
                try:
                    # Use environment variables for endpoint and key
                    endpoint = os.getenv("AZURE_DOC_INTELLIGENCE_ENDPOINT")
                    api_key = os.getenv("AZURE_DOC_INTELLIGENCE_KEY")
                    model = (
                        os.getenv("AZURE_OPENAI_DEPLOYMENT") or "your-deployment-name"
                    )

                    if not endpoint or not api_key:
                        st.error(
                            "Bitte stellen Sie sicher, dass AZURE_DOC_INTELLIGENCE_ENDPOINT und AZURE_DOC_INTELLIGENCE_KEY in Ihrer .env-Datei festgelegt sind."
                        )
                        return

                    with (
                        tempfile.NamedTemporaryFile(
                            delete=False, suffix=".pdf"
                        ) as tmp1,
                        tempfile.NamedTemporaryFile(
                            delete=False, suffix=".pdf"
                        ) as tmp2,
                    ):
                        tmp1.write(uploaded_file1.getvalue())
                        tmp2.write(uploaded_file2.getvalue())
                        tmp1_path = tmp1.name
                        tmp2_path = tmp2.name

                    doc1_analysis = analyze_pdf_with_doc_intelligence(
                        tmp1_path, endpoint, api_key
                    )
                    doc2_analysis = analyze_pdf_with_doc_intelligence(
                        tmp2_path, endpoint, api_key
                    )

                    os.remove(tmp1_path)
                    os.remove(tmp2_path)

                    doc1_text = doc1_analysis["content"]
                    doc2_text = doc2_analysis["content"]

                    result_json_string = compare_insurance_documents(
                        doc1_text, doc2_text, model
                    )

                    try:
                        # Find the start and end of the JSON block
                        json_start = result_json_string.find("{")
                        json_end = result_json_string.rfind("}") + 1
                        if json_start != -1 and json_end != 0:
                            result_json_string = result_json_string[json_start:json_end]
                            result_data = json.loads(result_json_string)
                        else:
                            # If no JSON block is found, raise an error to be caught below
                            raise ValueError(
                                "No JSON object found in the model's response."
                            )
                    except (json.JSONDecodeError, ValueError) as json_error:
                        st.error(
                            f"Fehler beim Parsen der JSON-Antwort des Modells: {json_error}"
                        )
                        st.info(
                            "Tipp: Überprüfen Sie die 'Raw Model Output' oben, um zu sehen, was das Modell zurückgegeben hat. Möglicherweise müssen Sie den Prompt anpassen oder ein anderes Modell ausprobieren."
                        )
                        return

                    st.subheader("Vergleichsergebnis")

                    if "insurers" in result_data and len(result_data["insurers"]) == 2:
                        st.header(
                            f"{result_data['insurers'][0]} vs. {result_data['insurers'][1]}"
                        )

                    if "differences" in result_data:
                        for diff in result_data["differences"]:
                            st.markdown(
                                f"<h4>{diff['attribute']}</h4>", unsafe_allow_html=True
                            )
                            diff_col1, diff_col2 = st.columns(2)
                            with diff_col1:
                                st.markdown(diff["values"][0])
                            with diff_col2:
                                st.markdown(diff["values"][1])
                            st.divider()

                except Exception as e:
                    st.error(f"Ein Fehler ist aufgetreten: {e}")


if __name__ == "__main__":
    main()
