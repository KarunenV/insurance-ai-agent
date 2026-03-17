// background.js — service worker for the PDF Agent extension.
chrome.runtime.onInstalled.addListener(() => {
  console.log('PDF Agent extension installed.');
});