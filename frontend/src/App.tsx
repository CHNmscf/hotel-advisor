import { Routes, Route } from 'react-router-dom'
import Layout from './components/Layout'
import Chat from './pages/Chat'
import Search from './pages/Search'
import HotelDetail from './pages/HotelDetail'
import Compare from './pages/Compare'
import Preferences from './pages/Preferences'

function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route path="/" element={<Chat />} />
        <Route path="/search" element={<Search />} />
        <Route path="/hotel/:id" element={<HotelDetail />} />
        <Route path="/compare" element={<Compare />} />
        <Route path="/preferences" element={<Preferences />} />
      </Route>
    </Routes>
  )
}

export default App
