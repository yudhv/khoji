import { StatusBar } from 'expo-status-bar';
import { StyleSheet, Text, View } from 'react-native';

export default function App() {
  return (
    <View style={styles.container}>
      <Text style={styles.title}>ਖੋਜੀ</Text>
      <Text style={styles.subtitle}>Khoji</Text>
      <Text style={styles.note}>Dev build is running. Changes will appear here.</Text>
      <StatusBar style="auto" />
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: '#fff',
    alignItems: 'center',
    justifyContent: 'center',
    padding: 24,
  },
  title: { fontSize: 48, fontWeight: '600' },
  subtitle: { fontSize: 20, color: '#555', marginTop: 4 },
  note: { fontSize: 14, color: '#888', marginTop: 24, textAlign: 'center' },
});
