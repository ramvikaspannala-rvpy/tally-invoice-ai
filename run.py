"""Press the VS Code Run button on this file to start the app, then open http://127.0.0.1:8000"""
import uvicorn

if __name__ == "__main__":
    print("Starting on http://127.0.0.1:8000  (press Ctrl+C to stop)")
    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=False)
