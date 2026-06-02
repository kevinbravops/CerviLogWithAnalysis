# Use of AI in the context of medical data for neurology

Bachelor thesis — Slovak University of Technology in Bratislava  
Faculty of Electrical Engineering and Information Technology  
Academic year: 2025/2026  
Author: Vladyslav Baranets  

## Keywords
AI in medicine, pose estimation, head tracking, cervical dystonia, 
PnP, MediaPipe, FFT tremor detection, Modified Tsui Scale

## Abstract
This thesis addresses the challenge of remote monitoring of patients with cervical dystonia, a neurological condition requiring periodic assessment of treatment efficacy that is complicated by long waiting times in overloaded neurological outpatient clinics.
The proposed solution extends CerviLog, an existing open-source patient registry system, with an automated video analysis pipeline. The pipeline estimates head orientation angles across three axes using MediaPipe facial landmark detection and the Perspective-n-Point algorithm, detects tremor using FFT-based frequency analysis, and computes a proxy score based on the Modified Tsui Scale — a standardised clinical instrument for assessing cervical dystonia severity. The system was implemented as a Python microservice communicating with the C# backend via WebSocket, integrated into the existing clinical workflow without modifying core registry functionality.
Validation was performed on recordings from three patients with clinically confirmed cervical dystonia and four control subjects. Head angle estimation achieved a mean absolute error of 2.22° for pitch and 4.23° for roll. Tremor detection achieved a sensitivity of 100% and specificity of 67%. Comparison of TSUI proxy scores with clinical assessments revealed systematic differences attributable to methodological incompatibility between the clinical protocol and the recording conditions expected by the algorithm. Known limitations include susceptibility to gimbal lock artefacts, false positive tremor detection during active head movements, and the absence of shoulder elevation measurement.
The results suggest that the system has potential as a remote screening and monitoring tool, capable of providing objective and reproducible measurements to support clinical decision-making without requiring specialised equipment beyond a standard camera.


## Repository structure
- `pythonanalyzer_logic.py` — Python AI analysis service
- `pythonanalyzer_server.py` — WebSocket server
- `Bachelor_Baranets.docx` — Full thesis document
- `NeuroMedia.API` - API layer of CerviLog WEB application
- `NeuroMedia.WebUI` - Frontend of WEB application

## Technologies
- Python, MediaPipe, OpenCV, NumPy
- C#, ASP.NET Core, Entity Framework
- PostgreSQL, Azure Blob Storage

## Local Run

```bash
python -m venv .venv
pip install -r requirements.txt
python pythonanalyzer_server.py
```
### Note: matplotlib is used only for debugging.

The service starts on `0.0.0.0:5001`.

WebSocket endpoint:

```text
ws://localhost:5001/ws/analyze
```

Manual analysis:

```bash
python pythonanalyzer_logic.py --video "videoPath.mp4"
```

Disable initial-frame calibration for a protocol-controlled recording:

```bash
python pythonanalyzer_logic.py --video "videoPath.mp4" --calibration-frames 0
```

## Deployment Notes

- Add authentication before production use.
- Validate video format before analysis, only mp4 is available now.
- Keep persistent logs outside the container.
- Store uploaded videos in controlled storage if they must be retained.
