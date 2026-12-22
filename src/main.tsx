import React from 'react';
import ReactDOM from 'react-dom/client';
import App from './App';
import './style.css';
import OverlayPanel from './Overlay';

ReactDOM.createRoot(document.getElementById('root')!).render(<React.StrictMode>{new URLSearchParams(location.search).get('overlay') === '1' ? <OverlayPanel /> : <App />}</React.StrictMode>);
