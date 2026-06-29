# national-ai-hackathon-2026-genova

# POLARIS AI – Controversy Intelligence Engine

POLARIS AI is an AI-powered platform that analyzes the controversy level of statements, topics, and claims by examining online discussions, sentiment, and audience polarization. The system generates a **Polarization & Controversy Index (PCI)** score along with detailed insights explaining why a topic is controversial.

## Features

* 🔍 Controversy detection and scoring
* 📊 Polarization & Controversy Index (PCI)
* 💬 Reddit discussion analysis
* 😊 Sentiment and emotion analysis
* ⚖️ Stance detection (support, oppose, neutral)
* 📈 Audience divergence measurement
* 📝 Evidence-backed controversy explanations
* 🌐 Interactive Streamlit dashboard

## Project Structure

```text
POLARIS-AI/
│
├── frontend/          # Streamlit user interface
├── backend/           # FastAPI backend services
├── models/            # Data models and schemas
├── utils/             # Helper functions and configurations
├── mock_data/         # Sample datasets for testing
├── extension-demo/    # Browser extension prototype
├── pipeline.py        # Main analysis pipeline
└── requirements.txt
```

## Installation

1. Clone the repository:

```bash
git clone https://github.com/your-username/polaris-ai.git
cd polaris-ai
```

2. Install dependencies:

```bash
pip install -r requirements.txt
```

## Running the Application

### Start the Backend

```bash
python backend/main.py
```

### Launch the Frontend

```bash
streamlit run frontend/app.py
```

## Technology Stack

* Python
* FastAPI
* Streamlit
* PRAW (Reddit API)
* Transformers
* Sentence Transformers
* Scikit-learn
* Pandas
* NumPy

## How It Works

1. User submits a statement or topic.
2. Relevant online discussions are collected.
3. The system analyzes sentiment, stance, and emotional intensity.
4. Polarization metrics are computed.
5. A PCI score is generated.
6. The platform provides an explanation supported by extracted evidence.

## Future Improvements

* Multi-platform social media integration
* Real-time controversy tracking
* Advanced visualization dashboards
* Historical trend analysis
* Browser extension deployment

## License

This project is developed for educational and research purposes.
