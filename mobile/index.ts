import { registerRootComponent } from 'expo';

import App from './App';
import './src/alerts'; // defines the background outlook refresh at global scope (D-033)

// registerRootComponent calls AppRegistry.registerComponent('main', () => App);
// It also ensures that whether you load the app in Expo Go or in a native build,
// the environment is set up appropriately
registerRootComponent(App);
